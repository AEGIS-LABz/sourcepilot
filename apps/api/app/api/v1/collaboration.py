"""Project collaboration API: invitations are copied by the owner, never emailed automatically."""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.routes import get_store
from app.db.collaboration import CollaborationStore
from app.security.auth import get_current_user

router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user)])


class InviteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient_email: str = Field(min_length=3, max_length=320)
    role: Literal["buyer", "reviewer", "approver"] = "reviewer"


class AcceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=200)


class CommentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=5000)


@router.get("/projects/{project_id}/team")
async def team(project_id: str, store=Depends(get_store)):
    return await CollaborationStore(store).list_team(project_id)


@router.post("/projects/{project_id}/invites")
async def invite(project_id: str, body: InviteBody, store=Depends(get_store)):
    return await CollaborationStore(store).create_invite(project_id, body.recipient_email, body.role)


@router.post("/invites/accept")
async def accept(body: AcceptBody, store=Depends(get_store), user=Depends(get_current_user)):
    return await CollaborationStore(store).accept_invite(body.token, user.email, user.email_verified)


@router.delete("/projects/{project_id}/invites/{invite_id}")
async def revoke_invite(project_id: str, invite_id: str, store=Depends(get_store)):
    await CollaborationStore(store).revoke_invite(project_id, invite_id)
    return {"revoked": True}


@router.delete("/projects/{project_id}/members/{user_id}")
async def revoke_member(project_id: str, user_id: str, store=Depends(get_store)):
    await CollaborationStore(store).revoke_member(project_id, user_id)
    return {"revoked": True}


@router.post("/projects/{project_id}/comments")
async def comment(project_id: str, body: CommentBody, store=Depends(get_store)):
    return await CollaborationStore(store).add_comment(project_id, body.body)
