"""Stable training item identifiers shared by validation and progression."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CurriculumItem:
    item_id: str
    kind: str
    track_id: str


_MODULE_SIZES = {
    "tracker-01": 1,
    "tracker-02": 8,
    "tracker-03": 9,
    "tracker-04": 10,
    "leader-01": 12,
    "leader-02": 13,
    "leader-03": 15,
    "leader-04": 13,
    "leader-05": 17,
    "leader-06": 15,
    "leader-07": 18,
    "leader-08": 6,
}

QUIZ_ITEM_IDS = frozenset(
    {
        "tracker-02-08",
        "tracker-03-09",
        "tracker-04-10",
        "leader-02-13",
        "leader-03-15",
        "leader-04-13",
        "leader-05-17",
        "leader-06-15",
        "leader-07-18",
    }
)


def _build_items() -> tuple[CurriculumItem, ...]:
    items: list[CurriculumItem] = []
    for module_id, size in _MODULE_SIZES.items():
        track_id = "run-tracker" if module_id.startswith("tracker-") else "run-leader"
        for number in range(1, size + 1):
            item_id = f"{module_id}-{number:02d}"
            items.append(
                CurriculumItem(
                    item_id=item_id,
                    kind="quiz" if item_id in QUIZ_ITEM_IDS else "lesson",
                    track_id=track_id,
                )
            )
    return tuple(items)


CURRICULUM_ITEMS = _build_items()
ITEMS_BY_ID = {item.item_id: item for item in CURRICULUM_ITEMS}
TRACK_ITEM_IDS = {
    track_id: frozenset(
        item.item_id for item in CURRICULUM_ITEMS if item.track_id == track_id
    )
    for track_id in ("run-tracker", "run-leader")
}
