# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import logging
import traceback
from contextlib import suppress
from typing import Any

import rq
from crum import get_current_request, get_current_user
from django.db import DatabaseError
from django.db.models import Model
from django.http import HttpRequest
from rest_framework import status
from rest_framework.exceptions import NotAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer
from rest_framework.views import exception_handler as drf_exception_handler

from cvat.apps.access_tokens.models import AccessToken
from cvat.apps.access_tokens.serializers import AccessTokenReadSerializer
from cvat.apps.dataset_manager.tracks_counter import TracksCounter
from cvat.apps.dataset_manager.util import LockNotAvailableError
from cvat.apps.engine.models import (
    CloudStorage,
    Comment,
    Issue,
    Job,
    Label,
    Project,
    ShapeType,
    Task,
)
from cvat.apps.engine.rq import BaseRQMeta
from cvat.apps.engine.serializers import (
    BasicUserSerializer,
    CloudStorageReadSerializer,
    CommentReadSerializer,
    IssueReadSerializer,
    JobReadSerializer,
    LabelSerializer,
    ProjectReadSerializer,
    TaskReadSerializer,
)
from cvat.apps.events import utils
from cvat.apps.iam.account_deletion import AccountPendingDeletion
from cvat.apps.iam.models import User, UserDeletionTimer
from cvat.apps.iam.serializers import UserDeletionTimerReadSerializer
from cvat.apps.organizations.models import Invitation, Membership, Organization
from cvat.apps.organizations.serializers import (
    InvitationReadSerializer,
    MembershipReadSerializer,
    OrganizationReadSerializer,
)
from cvat.apps.webhooks.models import Webhook
from cvat.apps.webhooks.serializers import WebhookReadSerializer
from cvat.utils import django_database as db_utils
from cvat.utils.http import ResourceIsBusyApiException

from .cache import get_cache
from .const import WORKING_TIME_RESOLUTION, WORKING_TIME_SCOPE
from .event import event_scope, get_remote_addr, record_server_event
from .utils import compute_working_time_per_ids


def project_id(instance):
    if isinstance(instance, Project):
        return instance.id

    try:
        pid = getattr(instance, "project_id", None)
        if pid is None:
            return instance.get_project_id()
        return pid
    except Exception:
        return None


def organization_id(instance):
    if isinstance(instance, Organization):
        return instance.id

    try:
        return getattr(instance, "organization_id", None)
    except Exception:
        return None


def task_id(instance):
    if isinstance(instance, Task):
        return instance.id

    try:
        tid = getattr(instance, "task_id", None)
        if tid is None:
            return instance.get_task_id()
        return tid
    except Exception:
        return None


def job_id(instance):
    if isinstance(instance, Job):
        return instance.id

    try:
        jid = getattr(instance, "job_id", None)
        if jid is None:
            return instance.get_job_id()
        return jid
    except Exception:
        return None


def _get_value(obj, key):
    if obj is not None:
        if isinstance(obj, dict):
            return obj.get(key, None)
        return getattr(obj, key, None)

    return None


def get_user(instance=None) -> User | dict | None:
    def _get_user_from_rq_job(rq_job: rq.job.Job) -> dict | None:
        if user := BaseRQMeta.for_job(rq_job).user:
            return user.to_dict()
        return None

    # Try to get current user from request
    user = get_current_user()
    if user is not None:
        return user

    # Try to get user from rq_job
    if isinstance(instance, rq.job.Job):
        return _get_user_from_rq_job(instance)
    else:
        rq_job = rq.get_current_job()
        if rq_job:
            return _get_user_from_rq_job(rq_job)

    if isinstance(instance, User):
        return instance

    return None


def get_request(instance=None):
    if isinstance(instance, (HttpRequest, Request)):
        return instance

    def _get_request_from_rq_job(rq_job: rq.job.Job) -> dict | None:
        if request := BaseRQMeta.for_job(rq_job).request:
            return request.to_dict()
        return None

    request = get_current_request()
    if request is not None:
        return request

    if isinstance(instance, rq.job.Job):
        return _get_request_from_rq_job(instance)
    else:
        rq_job = rq.get_current_job()
        if rq_job:
            return _get_request_from_rq_job(rq_job)

    return None


def request_info(instance=None):
    request = get_request(instance)
    request_headers = _get_value(request, "headers")

    data = {
        "id": _get_value(request, "uuid"),
        "user_agent": request_headers.get("User-Agent") if request_headers is not None else None,
    }

    access_token = getattr(request, "auth", None)
    if isinstance(access_token, AccessToken):
        data["access_token_id"] = access_token.id

    if remote_addr := get_remote_addr(request):
        data["remote_addr"] = remote_addr

    return data


def user_id(instance=None):
    current_user = get_user(instance)
    return _get_value(current_user, "id")


def user_name(instance=None):
    current_user = get_user(instance)
    return _get_value(current_user, "username")


def user_email(instance=None):
    current_user = get_user(instance)
    return _get_value(current_user, "email") or None


def organization_slug(instance):
    if isinstance(instance, Organization):
        return instance.slug

    try:
        org = getattr(instance, "organization", None)
        if org is None:
            return instance.get_organization_slug()
        return org.slug
    except Exception:
        return None


def get_instance_diff(old_data, data):
    diff = {}
    for prop, value in data.items():
        old_value = old_data.get(prop)
        if old_value != value:
            diff[prop] = {
                "old_value": old_value,
                "new_value": value,
            }

    return diff


def _cleanup_fields(obj: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "slug",
        "id",
        "name",
        "username",
        "display_name",
        "message",
        "organization",
        "project",
        "size",
        "task",
        "tasks",
        "job",
        "jobs",
        "comments",
        "url",
        "issues",
        "attributes",
        "key",
    )
    subfields = ("url",)

    data = {}
    for k, v in obj.items():
        if k in fields:
            continue
        if isinstance(v, dict):
            data[k] = {kk: vv for kk, vv in v.items() if kk not in subfields}
        else:
            data[k] = v
    return data


def _get_object_name(instance):
    if (
        isinstance(instance, Organization)
        or isinstance(instance, Project)
        or isinstance(instance, Task)
        or isinstance(instance, Job)
        or isinstance(instance, Label)
    ):
        return getattr(instance, "name", None)

    if isinstance(instance, User):
        return getattr(instance, "username", None)

    if isinstance(instance, CloudStorage):
        return getattr(instance, "display_name", None)

    if isinstance(instance, Comment):
        return getattr(instance, "message", None)

    return None


SERIALIZERS: list[tuple[type[Model], type[BaseSerializer]]] = [
    (AccessToken, AccessTokenReadSerializer),
    (Organization, OrganizationReadSerializer),
    (Project, ProjectReadSerializer),
    (Task, TaskReadSerializer),
    (Job, JobReadSerializer),
    (User, BasicUserSerializer),
    (UserDeletionTimer, UserDeletionTimerReadSerializer),
    (CloudStorage, CloudStorageReadSerializer),
    (Issue, IssueReadSerializer),
    (Comment, CommentReadSerializer),
    (Label, LabelSerializer),
    (Membership, MembershipReadSerializer),
    (Invitation, InvitationReadSerializer),
    (Webhook, WebhookReadSerializer),
]


def get_serializer(instance: Model) -> BaseSerializer | None:
    context = {"request": get_current_request()}

    for model, serializer_class in SERIALIZERS:
        if isinstance(instance, model):
            return serializer_class(instance=instance, context=context)

    return None


SERIALIZER_CLEAN_UP_FIELDS = [
    (ProjectReadSerializer, ["tasks", "labels"]),
    (TaskReadSerializer, ["jobs", "labels"]),
    (JobReadSerializer, ["labels", "issues", "replicas_count"]),
    (IssueReadSerializer, ["comments"]),
]


def get_cleaned_up_serializer(instance):
    serializer = get_serializer(instance)
    if serializer:
        serializer.fields.pop("url", None)
        for serializer_class, fields_to_pop in SERIALIZER_CLEAN_UP_FIELDS:
            if isinstance(serializer, serializer_class):
                for field in fields_to_pop:
                    serializer.fields.pop(field, None)
    return serializer


from cvat.apps.engine.log import ServerLogManager

slogger = ServerLogManager(__name__)


def handle_create(scope, instance, **kwargs):
    oid = organization_id(instance)
    oslug = organization_slug(instance)
    pid = project_id(instance)
    tid = task_id(instance)
    jid = job_id(instance)
    uid = user_id(instance)
    uname = user_name(instance)
    uemail = user_email(instance)

    serializer = get_cleaned_up_serializer(instance=instance)
    try:
        payload = serializer.data
    except Exception:
        payload = {}

    payload = _cleanup_fields(obj=payload)
    record_server_event(
        scope=scope,
        request_info=request_info(),
        on_commit=True,
        obj_id=getattr(instance, "id", None),
        obj_name=_get_object_name(instance),
        org_id=oid,
        org_slug=oslug,
        project_id=pid,
        task_id=tid,
        job_id=jid,
        user_id=uid,
        user_name=uname,
        user_email=uemail,
        payload=payload,
    )


def handle_update(scope, instance, old_instance, **kwargs):
    oid = organization_id(instance)
    oslug = organization_slug(instance)
    pid = project_id(instance)
    tid = task_id(instance)
    jid = job_id(instance)
    uid = user_id(instance)
    uname = user_name(instance)
    uemail = user_email(instance)

    old_serializer = get_cleaned_up_serializer(instance=old_instance)
    serializer = get_cleaned_up_serializer(instance=instance)
    diff = get_instance_diff(old_data=old_serializer.data, data=serializer.data)

    for prop, change in diff.items():
        change = _cleanup_fields(change)
        record_server_event(
            scope=scope,
            request_info=request_info(),
            on_commit=True,
            obj_name=prop,
            obj_id=getattr(instance, f"{prop}_id", None),
            obj_val=str(change["new_value"]),
            org_id=oid,
            org_slug=oslug,
            project_id=pid,
            task_id=tid,
            job_id=jid,
            user_id=uid,
            user_name=uname,
            user_email=uemail,
            payload={"old_value": change["old_value"]},
        )


def handle_delete(scope, instance, store_in_deletion_cache=False, **kwargs):
    deletion_cache = get_cache()
    instance_id = getattr(instance, "id", None)
    if store_in_deletion_cache:
        deletion_cache.set(
            instance.__class__,
            instance_id,
            {
                "oid": organization_id(instance),
                "oslug": organization_slug(instance),
                "pid": project_id(instance),
                "tid": task_id(instance),
                "jid": job_id(instance),
            },
        )
        return

    instance_meta_info = deletion_cache.pop(instance.__class__, instance_id)
    if instance_meta_info:
        oid = instance_meta_info["oid"]
        oslug = instance_meta_info["oslug"]
        pid = instance_meta_info["pid"]
        tid = instance_meta_info["tid"]
        jid = instance_meta_info["jid"]
    else:
        oid = organization_id(instance)
        oslug = organization_slug(instance)
        pid = project_id(instance)
        tid = task_id(instance)
        jid = job_id(instance)

    uid = user_id(instance)
    uname = user_name(instance)
    uemail = user_email(instance)

    record_server_event(
        scope=scope,
        request_info=request_info(),
        on_commit=True,
        obj_id=instance_id,
        obj_name=_get_object_name(instance),
        org_id=oid,
        org_slug=oslug,
        project_id=pid,
        task_id=tid,
        job_id=jid,
        user_id=uid,
        user_name=uname,
        user_email=uemail,
    )


def handle_annotations_change(instance: Job, annotations, action, **kwargs):
    def filter_data(data):
        return {
            "id": data["id"],
        }

    in_mem_counter = TracksCounter()
    in_mem_counter.load_tracks_from_job(instance.id, annotations.get("tracks", []))

    in_db_counter = TracksCounter()
    if action == "update" and annotations.get("tracks", []):
        in_db_counter.load_tracks_from_db(
            parent_labeledtrack_qs_filter=lambda x: x.filter(
                pk__in=(track["id"] for track in annotations["tracks"])
            ),
            child_labeledtrack_qs_filter=lambda x: x.filter(
                parent_id__in=(track["id"] for track in annotations["tracks"])
            ),
        )

    def filter_track(track):
        job_id = instance.id
        track_id = track["id"]

        in_mem_shapes = in_mem_counter.count_track_shapes(job_id, track_id)
        in_mem_visible_shapes = in_mem_shapes["manual"] + in_mem_shapes["interpolated"]
        filtered_data = filter_data(track)

        if action == "create":
            filtered_data["visible_shapes_count_diff"] = in_mem_visible_shapes
        elif action == "delete":
            filtered_data["visible_shapes_count_diff"] = -in_mem_visible_shapes
        elif action == "update":
            # when track is just updated, it may lead to both new or deleted visible shapes
            in_db_shapes = in_db_counter.count_track_shapes(job_id, track_id)
            in_db_visible_shapes = in_db_shapes["manual"] + in_db_shapes["interpolated"]
            filtered_data["visible_shapes_count_diff"] = (
                in_db_visible_shapes - in_mem_visible_shapes
            )

        filtered_data["shapes"] = [filter_data(s) for s in track["shapes"]]
        return filtered_data

    oid = organization_id(instance)
    oslug = organization_slug(instance)
    pid = project_id(instance)
    tid = task_id(instance)
    jid = job_id(instance)
    uid = user_id(instance)
    uname = user_name(instance)
    uemail = user_email(instance)
    request_info_ = request_info()

    tags = [filter_data(tag) for tag in annotations.get("tags", [])]
    if tags:
        record_server_event(
            scope=event_scope(action, "tags"),
            request_info=request_info_,
            on_commit=True,
            count=len(tags),
            org_id=oid,
            org_slug=oslug,
            project_id=pid,
            task_id=tid,
            job_id=jid,
            user_id=uid,
            user_name=uname,
            user_email=uemail,
            payload={"tags": tags},
        )

    shapes_by_type = {shape_type[0]: [] for shape_type in ShapeType.choices()}
    for shape in annotations.get("shapes", []):
        shapes_by_type[shape["type"]].append(filter_data(shape))

    scope = event_scope(action, "shapes")
    for shape_type, shapes in shapes_by_type.items():
        if shapes:
            record_server_event(
                scope=scope,
                request_info=request_info_,
                on_commit=True,
                obj_name=shape_type,
                count=len(shapes),
                org_id=oid,
                org_slug=oslug,
                project_id=pid,
                task_id=tid,
                job_id=jid,
                user_id=uid,
                user_name=uname,
                user_email=uemail,
                payload={"shapes": shapes},
            )

    tracks_by_type = {shape_type[0]: [] for shape_type in ShapeType.choices()}
    for track in annotations.get("tracks", []):
        filtered_track = filter_track(track)
        tracks_by_type[track["shapes"][0]["type"]].append(filtered_track)

    scope = event_scope(action, "tracks")
    for track_type, tracks in tracks_by_type.items():
        if tracks:
            record_server_event(
                scope=scope,
                request_info=request_info_,
                on_commit=True,
                obj_name=track_type,
                count=len(tracks),
                org_id=oid,
                org_slug=oslug,
                project_id=pid,
                task_id=tid,
                job_id=jid,
                user_id=uid,
                user_name=uname,
                user_email=uemail,
                payload={"tracks": tracks},
            )


def handle_dataset_io(
    instance: Project | Task | Job,
    action: str,
    *,
    format_name: str,
    cloud_storage_id: int | None,
    **payload_fields,
) -> None:
    payload = {"format": format_name, **payload_fields}

    if cloud_storage_id:
        payload["cloud_storage"] = {"id": cloud_storage_id}

    record_server_event(
        scope=event_scope(action, "dataset"),
        request_info=request_info(),
        org_id=organization_id(instance),
        org_slug=organization_slug(instance),
        project_id=project_id(instance),
        task_id=task_id(instance),
        job_id=job_id(instance),
        user_id=user_id(instance),
        user_name=user_name(instance),
        user_email=user_email(instance),
        payload=payload,
    )


def handle_dataset_export(
    instance: Project | Task | Job,
    *,
    format_name: str,
    cloud_storage_id: int | None,
    save_images: bool,
) -> None:
    handle_dataset_io(
        instance,
        "export",
        format_name=format_name,
        cloud_storage_id=cloud_storage_id,
        save_images=save_images,
    )


def handle_dataset_import(
    instance: Project | Task | Job,
    *,
    format_name: str,
    cloud_storage_id: int | None,
) -> None:
    handle_dataset_io(
        instance, "import", format_name=format_name, cloud_storage_id=cloud_storage_id
    )


def handle_function_call(
    function_id: str,
    target: Task | Job,
    **payload_fields,
) -> None:
    record_server_event(
        scope=event_scope("call", "function"),
        request_info=request_info(),
        project_id=project_id(target),
        task_id=task_id(target),
        job_id=job_id(target),
        user_id=user_id(),
        user_name=user_name(),
        user_email=user_email(),
        payload={
            "function": {"id": function_id},
            **payload_fields,
        },
    )


def handle_rq_exception(rq_job: rq.job.Job, exc_type: type[Exception], exc_value: Exception, tb):
    if utils.should_skip_rq_exception_event_recording(rq_job=rq_job, exc_value=exc_value):
        return False

    rq_job_meta = BaseRQMeta.for_job(rq_job)
    oid = rq_job_meta.org_id
    oslug = rq_job_meta.org_slug
    pid = rq_job_meta.project_id
    tid = rq_job_meta.task_id
    jid = rq_job_meta.job_id
    uid = user_id(rq_job)
    uname = user_name(rq_job)
    uemail = user_email(rq_job)
    tb_strings = traceback.format_exception(exc_type, exc_value, tb)

    payload = {
        "message": tb_strings[-1].rstrip("\n"),
        "stack": "".join(tb_strings),
    }

    record_server_event(
        scope="send:exception",
        request_info=request_info(instance=rq_job),
        count=1,
        org_id=oid,
        org_slug=oslug,
        project_id=pid,
        task_id=tid,
        job_id=jid,
        user_id=uid,
        user_name=uname,
        user_email=uemail,
        payload=payload,
    )

    return False


def exception_handler(exc: Exception, context) -> Response | None:
    if isinstance(exc, DatabaseError):
        if db_utils.is_lock_timeout_error(exc):
            exc = ResourceIsBusyApiException()
    elif isinstance(exc, LockNotAvailableError):
        exc = ResourceIsBusyApiException()

    return drf_exception_handler(exc=exc, context=context)


def handle_viewset_exception(exc: Exception, context):
    response = exception_handler(exc, context)

    IGNORED_EXCEPTION_CLASSES = (NotAuthenticated, AccountPendingDeletion)
    if isinstance(exc, IGNORED_EXCEPTION_CLASSES):
        return response

    # the standard DRF exception handler only handle APIException, Http404 and PermissionDenied
    # exceptions types, any other will cause a 500 error
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    if response is not None:
        status_code = response.status_code

    record_request_exception(
        exc,
        request=context["request"],
        view=context["view"],
        status_code=status_code,
    )
    return response


def record_request_exception(
    exc: BaseException,
    *,
    request: HttpRequest | Request,
    view=None,
    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
) -> None:
    django_request = request._request if isinstance(request, Request) else request
    # DRF exception handler may have already recorded an event and set this flag.
    if getattr(django_request, "_exception_event_recorded", False):
        return

    try:
        org = None
        with suppress(Exception):
            org = request.iam_context["organization"]

        user_info = {"user_id": None, "user_name": None, "user_email": None}
        with suppress(Exception):
            user = getattr(request, "user", None)
            user_info = {
                "user_id": getattr(user, "id", None),
                "user_name": getattr(user, "username", None),
                "user_email": getattr(user, "email", None),
            }

        tb_strings = traceback.format_exception(type(exc), exc, exc.__traceback__)

        payload = {
            "basename": getattr(view, "basename", None),
            "action": getattr(view, "action", None),
            "request": {
                "url": request.get_full_path(),
                # Django's GET contains URL query parameters for every HTTP method.
                "query_params": django_request.GET,
                "content_type": request.content_type,
                "method": request.method,
            },
            "message": tb_strings[-1].rstrip("\n"),
            "stack": "".join(tb_strings),
            "status_code": status_code,
        }

        record_server_event(
            scope="send:exception",
            request_info=request_info(django_request),
            count=1,
            org_id=getattr(org, "id", None),
            org_slug=getattr(org, "slug", None),
            payload=payload,
            **user_info,
        )
        django_request._exception_event_recorded = True
    except Exception:
        # Event serialization or logging may fail; do not raise another exception because of it.
        logging.getLogger(__name__).warning(
            "Could not record request exception event", exc_info=True
        )


def handle_client_events_push(request, data: dict):
    org = request.iam_context["organization"]

    working_time_per_ids = compute_working_time_per_ids(data)

    if data["events"]:
        common = {
            "user_id": request.user.id,
            "user_name": request.user.username,
            "user_email": request.user.email or None,
            "org_id": getattr(org, "id", None),
            "org_slug": getattr(org, "slug", None),
        }

        for ids, working_time in working_time_per_ids.items():
            job_id, task_id, project_id = ids
            if working_time["value"].total_seconds():
                value = working_time["value"] // WORKING_TIME_RESOLUTION
                record_server_event(
                    scope=WORKING_TIME_SCOPE,
                    request_info=request_info(),
                    # keep it in payload for backward compatibility
                    # but in the future it is much better to use a "duration" field
                    # because parsing JSON in SQL query is very slow
                    payload={"working_time": value},
                    timestamp=str(working_time["timestamp"].timestamp()),
                    duration=value,
                    project_id=project_id,
                    task_id=task_id,
                    job_id=job_id,
                    count=1,
                    **common,
                )


def handle_cache_item_create(
    item_type: str,
    target: str | None = None,
    target_id: int | None = None,
    size: int = 0,
    number: int | None = None,
    quality: int | None = None,
    **payload_fields,
) -> None:
    record_server_event(
        scope=event_scope("create", "cache_item"),
        request_info=request_info(),
        user_id=user_id(),
        user_name=user_name(),
        user_email=user_email(),
        payload={
            "cache_item": {
                "type": item_type,
                "target": target,
                "target_id": target_id,
                "number": number,
                "size": size,
                "quality": quality,
            },
            **payload_fields,
        },
    )


def handle_cache_item_read(
    item_type: str,
    target: str | None = None,
    target_id: int | None = None,
    size: int = 0,
    number: int | None = None,
    quality: int | None = None,
    **payload_fields,
) -> None:
    record_server_event(
        scope=event_scope("read", "cache_item"),
        request_info=request_info(),
        user_id=user_id(),
        user_name=user_name(),
        user_email=user_email(),
        payload={
            "cache_item": {
                "type": item_type,
                "target": target,
                "target_id": target_id,
                "number": number,
                "size": size,
                "quality": quality,
            },
            **payload_fields,
        },
    )
