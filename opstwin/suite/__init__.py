"""Additional OpsTwin business departments."""
from . import command, communication, documents, growth, insights, inventory, it, people, planning, prospects, registers, runtime, sales, specialist, strategy, workflow
from .shared import Slice, people as workspace_people


def mount(api, Auth, db, finance=None):
    @api.get("/suite/people-options", tags=["Workspace directory"])
    def get_people(auth: Auth, q: str = "", offset: Slice = 0):
        return workspace_people(*auth, q[:160], offset)

    for module in (people, planning, inventory, sales, workflow, communication, documents, growth, insights, prospects, registers, runtime, strategy):
        module.mount(api, Auth)
    it.mount(api, Auth, db)
    command.mount(api, Auth, finance)
    specialist.mount(api, Auth, finance)
