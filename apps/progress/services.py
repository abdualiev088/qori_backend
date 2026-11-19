"""Learned-ayah reads and writes, with the sync rules from docs/BACKEND.md:

- Invalid ayah numbers are dropped silently, as the app does.
- Replacing a surah's set is last-write-wins by the client's `updated_at`.
- Merging (first sign-in, or a guest joining an account) is a union, so nothing is lost.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from .models import LearnedAyah, SurahSync
from .surahs import ayah_count, is_valid_surah

Progress = dict[str, list[int]]


def clean_ayahs(surah: int, ayahs: Iterable[int]) -> set[int]:
    count = ayah_count(surah)
    return {a for a in ayahs if isinstance(a, int) and not isinstance(a, bool) and 1 <= a <= count}


def get_progress(user) -> Progress:
    """The same shape as the app's `hifdth.learned.v1`: {"68": [1, 2, 3]}, surahs and ayahs sorted."""
    by_surah: dict[int, list[int]] = defaultdict(list)
    for surah, ayah in LearnedAyah.objects.filter(user=user).order_by("surah", "ayah").values_list("surah", "ayah"):
        by_surah[surah].append(ayah)
    return {str(s): ayahs for s, ayahs in by_surah.items()}


def surah_ayahs(user, surah: int) -> list[int]:
    return list(LearnedAyah.objects.filter(user=user, surah=surah).order_by("ayah").values_list("ayah", flat=True))


@dataclass(frozen=True)
class ReplaceResult:
    applied: bool
    ayahs: list[int]
    updated_at: datetime


@transaction.atomic
def replace_surah(user, surah: int, ayahs: Iterable[int], updated_at: datetime | None = None) -> ReplaceResult:
    """Replaces one surah's learned set, unless the server already has a newer write."""
    updated_at = updated_at or timezone.now()
    sync = SurahSync.objects.select_for_update().filter(user=user, surah=surah).first()
    if sync and sync.updated_at > updated_at:
        return ReplaceResult(applied=False, ayahs=surah_ayahs(user, surah), updated_at=sync.updated_at)

    wanted = clean_ayahs(surah, ayahs)
    existing = set(LearnedAyah.objects.filter(user=user, surah=surah).values_list("ayah", flat=True))
    # Ayahs that stay learned keep their original learned_at.
    LearnedAyah.objects.filter(user=user, surah=surah, ayah__in=existing - wanted).delete()
    LearnedAyah.objects.bulk_create([LearnedAyah(user=user, surah=surah, ayah=a) for a in sorted(wanted - existing)])
    SurahSync.objects.update_or_create(user=user, surah=surah, defaults={"updated_at": updated_at})
    return ReplaceResult(applied=True, ayahs=sorted(wanted), updated_at=updated_at)


@transaction.atomic
def merge_progress(user, progress: dict[int, Iterable[int]]) -> Progress:
    """Adds every given ayah to the user's learned set. Nothing is removed.

    A merge doesn't move any surah's last-write clock, so a device's next
    normal PUT still applies even if its clock runs a little behind the server's.
    """
    rows = [
        LearnedAyah(user=user, surah=surah, ayah=a)
        for surah, ayahs in progress.items()
        if is_valid_surah(surah)
        for a in clean_ayahs(surah, ayahs)
    ]
    LearnedAyah.objects.bulk_create(rows, ignore_conflicts=True)
    return get_progress(user)


@transaction.atomic
def absorb_progress(target, source) -> None:
    """Moves `source`'s learned ayahs into `target` (union), keeping the earliest learned_at."""
    theirs = LearnedAyah.objects.filter(user=source)
    mine = {(r.surah, r.ayah): r for r in LearnedAyah.objects.filter(user=target)}
    new_rows, earlier = [], []
    for row in theirs:
        current = mine.get((row.surah, row.ayah))
        if current is None:
            new_rows.append(LearnedAyah(user=target, surah=row.surah, ayah=row.ayah, learned_at=row.learned_at))
        elif row.learned_at < current.learned_at:
            current.learned_at = row.learned_at
            earlier.append(current)
    LearnedAyah.objects.bulk_create(new_rows, ignore_conflicts=True)
    LearnedAyah.objects.bulk_update(earlier, ["learned_at"])

    # Each surah keeps the later of the two last-write times.
    target_syncs = {s.surah: s for s in SurahSync.objects.filter(user=target)}
    for sync in SurahSync.objects.filter(user=source):
        current = target_syncs.get(sync.surah)
        if current is None:
            SurahSync.objects.create(user=target, surah=sync.surah, updated_at=sync.updated_at)
        elif sync.updated_at > current.updated_at:
            current.updated_at = sync.updated_at
            current.save(update_fields=["updated_at"])
