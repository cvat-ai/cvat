# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, TypedDict

from django.db import transaction
from django.db.models import Count, Q, QuerySet
from rest_framework.exceptions import ValidationError

from cvat.apps.engine.models import CloudStorage, Project, Task
from cvat.apps.iam.models import User
from cvat.apps.organizations.models import Organization
from cvat.utils.django_database.utils import _ModelT

_USER_DELETION_VALIDATORS = []


class UserDeletionValidator(ABC):
    """
    Base class for user deletion validators.
    To add a new validator, inherit from this class and implement the `validate` method.
    Then call classmethod 'register_validator()' to enable the class as validator.
    """

    @classmethod
    def register_validator(cls):
        if cls not in _USER_DELETION_VALIDATORS:
            _USER_DELETION_VALIDATORS.append(cls)

    @abstractmethod
    def validate(self, user: User) -> None:
        """
        Perform validation before user deletion.

        If the user cannot be deleted, this method must raise
        rest_framework.exceptions.ValidationError with a description of the reason.
        Raise UserDeletionBlockedError to report each reason separately with its context.
        """


@dataclass
class UserDeletionBlocker:
    """One reason why a user cannot be deleted, with what a UI needs to offer a fix."""

    code: str
    message: str
    organization: Organization | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        org = self.organization
        return {
            "code": self.code,
            "message": self.message,
            "organization": org and {"id": org.id, "slug": org.slug, "name": org.name},
            **self.details,
        }


class UserDeletionBlockedError(ValidationError):
    """A ValidationError that keeps the structured reasons. Callers that only log it still can."""

    def __init__(self, blockers: list[UserDeletionBlocker]):
        super().__init__([blocker.message for blocker in blockers])
        self.blockers = blockers


def get_user_deletion_blockers(user: User) -> list[UserDeletionBlocker]:
    """
    Run every registered validator and collect all reasons, instead of stopping at the first.

    At most one reason per organization is returned: the first validator wins, so validators
    are registered from the most to the least fundamental. Ownership goes first: transferring
    the organization also resolves everything else tied to its owner (e.g. its paid plan).
    """
    blockers: list[UserDeletionBlocker] = []
    blocked_org_ids: set[int] = set()

    for ValidatorClass in _USER_DELETION_VALIDATORS:
        try:
            ValidatorClass().validate(user)
        except UserDeletionBlockedError as ex:
            for blocker in ex.blockers:
                if blocker.organization is None:
                    blockers.append(blocker)
                elif blocker.organization.id not in blocked_org_ids:
                    blocked_org_ids.add(blocker.organization.id)
                    blockers.append(blocker)
        except ValidationError as ex:
            details = ex.detail if isinstance(ex.detail, list) else [ex.detail]
            blockers.extend(UserDeletionBlocker(code="other", message=str(d)) for d in details)

    return blockers


def _get_organizations_to_delete(user: User) -> QuerySet[Organization]:
    """Organizations deleted with the user: owned, and with no member other than the owner."""
    db_orgs = (
        Organization.objects.filter(owner=user)
        .annotate(members_count=Count("members"))
        .filter(members_count__lt=2)
        .prefetch_related("members")
    )

    # The database schema allows a situation where Organization.owner
    # is not the same as the only member of the organization.
    # Therefore, we must explicitly check that the only member (if any) is the owner,
    # and handle cases where the organization has no members or inconsistent membership.
    return Organization.objects.filter(
        owner=user,
        id__in=[
            db_org.id
            for db_org in db_orgs
            if not db_org.members_count or db_org.members.first().user_id == user.id
        ],
    )


class _SharedOrganizationOwnerValidator(UserDeletionValidator):
    """
    PROTOTYPE: refuse while the user owns an organization that would be kept,
    which would be left without an owner.
    """

    def validate(self, user):
        kept_orgs = (
            Organization.objects.filter(owner=user)
            .exclude(id__in=_get_organizations_to_delete(user).values("id"))
            .annotate(other_members=Count("members", filter=~Q(members__user=user)))
            .order_by("slug")
        )
        blockers = [
            UserDeletionBlocker(
                code="org_has_members",
                message=(
                    f"Cannot delete a user who is the owner of the organization '{org.slug}', "
                    f"which has {org.other_members} other member(s)."
                ),
                organization=org,
                details={"members_count": org.other_members},
            )
            for org in kept_orgs
        ]
        if blockers:
            raise UserDeletionBlockedError(blockers)


# Registered at import, before any other layer's validators: see get_user_deletion_blockers
_SharedOrganizationOwnerValidator.register_validator()


class _DeletedResources(TypedDict):
    organization: list[int]
    project: list[int]
    task: list[int]
    cloud_storage: list[int]


@transaction.atomic
def delete_user_with_cleanup(user_id: int, dry_run: bool = True) -> _DeletedResources:
    """
    The function removes user and associated resources.

    It does not remove resources created in external organizations
    These resources are considered like "owned" by the organization
    as user has given control over them during creation.
    """

    deleted_resources: _DeletedResources = {
        "organization": [],
        "project": [],
        "task": [],
        "cloud_storage": [],
    }

    user = User.objects.select_for_update().get(pk=user_id)
    for ValidatorClass in _USER_DELETION_VALIDATORS:
        ValidatorClass().validate(user)

    db_orgs_to_delete = _get_organizations_to_delete(user).select_for_update()

    def filter_by_owner_and_org(queryset: QuerySet[_ModelT]) -> QuerySet[_ModelT]:
        return queryset.filter(owner=user).filter(
            Q(organization=None) | Q(organization__in=db_orgs_to_delete)
        )

    db_projects = list(filter_by_owner_and_org(Project.objects).select_for_update())
    db_tasks = list(filter_by_owner_and_org(Task.objects.filter(project=None)).select_for_update())
    db_cloud_storages = list(filter_by_owner_and_org(CloudStorage.objects).select_for_update())

    for resource_type, db_resources in (
        ("organization", db_orgs_to_delete),
        ("project", db_projects),
        ("task", db_tasks),
        ("cloud_storage", db_cloud_storages),
    ):
        for db_resource in db_resources:
            deleted_resources[resource_type].append(db_resource.id)

    if not dry_run:
        # call delete on each instance instead of qs.delete()
        # to perform custom .delete() method (e.g. query optimizations, audit logs) if any
        for db_resource in list(db_orgs_to_delete) + db_cloud_storages + db_projects + db_tasks:
            db_resource.delete()
        user.delete()

    return deleted_resources
