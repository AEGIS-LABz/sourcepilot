"""Recipient-bound project invitations and immutable team discussion."""
import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select, update

from app.db.collaboration_models import ProjectCommentRow, ProjectInviteRow, ProjectMembershipRow


TEAM_ROLES = {"buyer", "reviewer", "approver"}


class CollaborationStore:
    def __init__(self, store):
        self.store = store
        self.remote = hasattr(store, "_request")

    async def list_team(self, project_id):
        role = await self.store.require_project_permission(project_id)
        if self.remote:
            members = await self.store._request("GET", "sourcepilot_project_memberships", params={"project_id": f"eq.{project_id}", "order": "created_at.asc"})
            invites = await self.store._request("GET", "sourcepilot_project_invites", params={"project_id": f"eq.{project_id}",
                "select": "id,recipient_email,role,expires_at,accepted_at,revoked_at", "order": "created_at.desc"}) if role == "owner" else []
            comments = await self.store._request("GET", "sourcepilot_project_comments", params={"project_id": f"eq.{project_id}", "order": "created_at.desc", "limit": "100"})
        else:
            members = [{"user_id": row.user_id, "role": row.role} for row in (await self.store.session.execute(
                select(ProjectMembershipRow).where(ProjectMembershipRow.project_id == project_id))).scalars().all()]
            invites = [{"id": row.id, "recipient_email": row.recipient_email, "role": row.role,
                "expires_at": row.expires_at.isoformat(), "accepted_at": row.accepted_at.isoformat() if row.accepted_at else None,
                "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None} for row in (await self.store.session.execute(
                select(ProjectInviteRow).where(ProjectInviteRow.project_id == project_id))).scalars().all()] if role == "owner" else []
            comments = [{"id": row.id, "author_id": row.author_id, "body": row.body, "created_at": row.created_at.isoformat()}
                for row in (await self.store.session.execute(select(ProjectCommentRow).where(
                    ProjectCommentRow.project_id == project_id).order_by(ProjectCommentRow.created_at.desc()).limit(100))).scalars().all()]
        return {"role": role, "viewer_id": self.store.workspace_id, "members": members, "invites": invites, "comments": comments}

    async def create_invite(self, project_id, recipient_email, role):
        await self.store.require_project_permission(project_id, "manage")
        email = recipient_email.strip().lower()
        if role not in TEAM_ROLES or len(email) > 320 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise HTTPException(422, "Choose a buyer, reviewer or approver role and a valid recipient email")
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = datetime.now(timezone.utc)
        values = {"id": str(uuid.uuid4()), "project_id": project_id, "owner_id": self.store.workspace_id,
            "recipient_email": email, "role": role, "token_hash": digest, "expires_at": (now + timedelta(hours=48)).isoformat()}
        if self.remote:
            await self.store._request("POST", "sourcepilot_project_invites", body=values)
        else:
            values["expires_at"] = now + timedelta(hours=48)
            self.store.session.add(ProjectInviteRow(**values, created_at=now))
            await self.store.session.commit()
        return {"id": values["id"], "token": token, "recipient_email": email, "role": role,
            "expires_at": (now + timedelta(hours=48)).isoformat()}

    async def accept_invite(self, token, email, email_confirmed):
        if not email or not email_confirmed:
            raise HTTPException(403, "Confirm the invited email address before accepting this invitation")
        if not 20 <= len(token) <= 200:
            raise HTTPException(404, "Invitation unavailable, expired or already used")
        digest = hashlib.sha256(token.encode()).hexdigest()
        if self.remote:
            result = await self.store._request("POST", "rpc/sourcepilot_accept_project_invite", body={"p_token_hash": digest})
            if not result:
                raise HTTPException(404, "Invitation unavailable, expired or already used")
            return result
        now = datetime.now(timezone.utc)
        row = (await self.store.session.execute(update(ProjectInviteRow).where(
            ProjectInviteRow.token_hash == digest, ProjectInviteRow.recipient_email == email.strip().lower(),
            ProjectInviteRow.expires_at > now, ProjectInviteRow.accepted_at.is_(None), ProjectInviteRow.revoked_at.is_(None))
            .values(accepted_at=now).returning(ProjectInviteRow))).scalar_one_or_none()
        if row is None:
            await self.store.session.rollback()
            raise HTTPException(404, "Invitation unavailable, expired or already used")
        if row.owner_id == self.store.workspace_id:
            await self.store.session.rollback()
            raise HTTPException(409, "Project owners already have access")
        existing = (await self.store.session.execute(select(ProjectMembershipRow).where(
            ProjectMembershipRow.project_id == row.project_id, ProjectMembershipRow.user_id == self.store.workspace_id))).scalar_one_or_none()
        if existing:
            existing.role = row.role
        else:
            self.store.session.add(ProjectMembershipRow(id=str(uuid.uuid4()), project_id=row.project_id,
                owner_id=row.owner_id, user_id=self.store.workspace_id, role=row.role, created_at=now))
        await self.store.session.commit()
        return {"project_id": row.project_id, "role": row.role}

    async def revoke_invite(self, project_id, invite_id):
        await self.store.require_project_permission(project_id, "manage")
        if self.remote:
            await self.store._request("PATCH", "sourcepilot_project_invites", params={"id": f"eq.{invite_id}", "project_id": f"eq.{project_id}"},
                body={"revoked_at": datetime.now(timezone.utc).isoformat()})
        else:
            await self.store.session.execute(update(ProjectInviteRow).where(ProjectInviteRow.id == invite_id,
                ProjectInviteRow.project_id == project_id).values(revoked_at=datetime.now(timezone.utc)))
            await self.store.session.commit()

    async def revoke_member(self, project_id, user_id):
        await self.store.require_project_permission(project_id, "manage")
        if user_id == self.store.workspace_id:
            raise HTTPException(422, "Project ownership cannot be removed through membership settings")
        if self.remote:
            await self.store._request("DELETE", "sourcepilot_project_memberships", params={"project_id": f"eq.{project_id}", "user_id": f"eq.{user_id}"})
        else:
            await self.store.session.execute(delete(ProjectMembershipRow).where(ProjectMembershipRow.project_id == project_id,
                ProjectMembershipRow.user_id == user_id))
            await self.store.session.commit()

    async def add_comment(self, project_id, body):
        await self.store.require_project_permission(project_id)
        text = body.strip()
        if not text or len(text) > 5000:
            raise HTTPException(422, "Comments must contain 1–5000 characters")
        values = {"id": str(uuid.uuid4()), "project_id": project_id, "author_id": self.store.workspace_id, "body": text}
        if self.remote:
            return (await self.store._request("POST", "sourcepilot_project_comments", body=values))[0]
        now = datetime.now(timezone.utc)
        self.store.session.add(ProjectCommentRow(**values, created_at=now))
        await self.store.session.commit()
        return {**values, "created_at": now.isoformat()}
