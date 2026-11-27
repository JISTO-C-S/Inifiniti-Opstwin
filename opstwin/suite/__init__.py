"""Additional OpsTwin business departments."""
from . import communication, documents, insights, inventory, it, people, planning, sales, workflow
from .shared import Slice, people as workspace_people


def mount(api, Auth, db):
    @api.get("/suite/people-options", tags=["Workspace directory"])
    def get_people(auth: Auth, q: str = "", offset: Slice = 0):
        return workspace_people(*auth, q[:160], offset)

    for module in (people, planning, inventory, sales, workflow, communication, documents, insights):
        module.mount(api, Auth)
    it.mount(api, Auth, db)
