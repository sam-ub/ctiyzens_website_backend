from app.modules.hubs.schemas import RoleCounts
from app.modules.hubs.service import _hub_out


class HubStub:
    def __init__(self) -> None:
        self.id = 3
        self.hub_name = "Cape Town Hub"
        self.hub_city = "Cape Town"
        self.country = "South Africa"
        self.hub_address = "1 Main Road"
        self.hub_image = None
        self.located_at = None
        self.hosting_organisation = "UrbanBetter"

    @property
    def members(self):
        raise AssertionError("HubOut must not read Hub.members")


def test_hub_out_does_not_read_orm_members() -> None:
    counts = RoleCounts(total=4, runners=3, hub_coordinators=1)

    hub = _hub_out(HubStub(), counts)

    assert hub.id == 3
    assert hub.hub_name == "Cape Town Hub"
    assert hub.members == counts
