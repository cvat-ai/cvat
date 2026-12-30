# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from typing import Any

from django.contrib.auth.models import Group
from django.test import override_settings
from rest_framework import status

from cvat.apps.engine.models import (
    Data,
    DimensionType,
    Job,
    JobType,
    MediaType,
    Project,
    Segment,
    Task,
)
from cvat.apps.engine.tests.utils import ApiTestBase
from cvat.apps.iam.models import User
from cvat.apps.quality_control import models
from cvat.apps.quality_control.backends.capabilities import get_backend_capabilities


def create_image_gt(task_id):
    data = Data.objects.create(size=1, chunk_size=1, image_quality=100)
    Task.objects.filter(pk=task_id).update(
        dimension=DimensionType.DIM_2D, media_type=MediaType.IMAGE, data=data
    )
    segment = Segment.objects.create(task_id=task_id, start_frame=0, stop_frame=0)
    return Job.objects.create(segment=segment, type=JobType.GROUND_TRUTH)


class TestQualityRequirementApiForDeletedAttributes(ApiTestBase):
    """Tests for regressions on https://github.com/cvat-ai/cvat/pull/11369"""

    @classmethod
    def setUpTestData(cls):
        group_admin, _ = Group.objects.get_or_create(name="admin")
        cls.admin = User.objects.create_superuser(username="admin", email="", password="admin")
        cls.admin.groups.add(group_admin)

    def setUp(self):
        super().setUp()

        response = self._post_request(
            "/api/tasks",
            self.admin,
            data={
                "name": "deleted attribute rules",
                "labels": [
                    {
                        "name": "car",
                        "type": "rectangle",
                        "attributes": [
                            {
                                "name": "color",
                                "mutable": False,
                                "input_type": "select",
                                "default_value": "red",
                                "values": ["red", "blue"],
                            },
                            {
                                "name": "size",
                                "mutable": False,
                                "input_type": "select",
                                "default_value": "large",
                                "values": ["large", "small"],
                            },
                        ],
                    }
                ],
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        task_id = response.json()["id"]
        create_image_gt(task_id)

        response = self._get_request("/api/labels", self.admin, query_params={"task_id": task_id})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        car_label = response.json()["results"][0]
        deleted_attribute = next(a for a in car_label["attributes"] if a["name"] == "size")
        self.stale_rule = {"spec_id": deleted_attribute["id"], "enabled": True}
        self.unknown_rule = {"spec_id": deleted_attribute["id"] + 1000, "enabled": True}

        self.settings = self._get_settings(task_id)
        self.base_rectangle = next(
            r for r in self.settings["requirements"] if r["annotation_type"] == "rectangle"
        )

        response = self._post_request(
            "/api/quality/settings/requirements",
            self.admin,
            data=self._make_requirement_payload(
                "deleted attribute rules", attribute_comparison={"rules": [self.stale_rule]}
            ),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.requirement = response.json()

        response = self._patch_request(
            f"/api/labels/{car_label['id']}",
            self.admin,
            data={"attributes": [{**deleted_attribute, "deleted": True}]},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

        self.settings = self._get_settings(task_id)

    def _get_settings(self, task_id: int) -> dict[str, Any]:
        response = self._get_request(
            "/api/quality/settings", self.admin, query_params={"task_id": task_id}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()["results"][0]

    def _make_requirement_payload(self, name: str, **fields) -> dict[str, Any]:
        return {
            "name": name,
            "settings_id": self.settings["id"],
            "parent_requirement": self.base_rectangle["id"],
            "metric": "accuracy",
            "required_score": 0.7,
            **fields,
        }

    def _retained_base_requirements(self) -> list[dict[str, Any]]:
        return [{"id": r["id"]} for r in self.settings["requirements"] if r["is_base"]]

    def _patch_settings_requirements(self, requirements: list[dict[str, Any]]):
        return self._patch_request(
            f"/api/quality/settings/{self.settings['id']}",
            self.admin,
            data={"requirements": requirements},
        )

    def test_can_update_requirement_referencing_deleted_attributes(self):
        response = self._patch_request(
            f"/api/quality/settings/requirements/{self.requirement['id']}",
            self.admin,
            data={"enabled": False, "attribute_comparison": {"rules": [self.stale_rule]}},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.json()["attribute_comparison"], {"rules": [self.stale_rule]})

    def test_can_copy_requirement_referencing_deleted_attributes(self):
        response = self._post_request(
            "/api/quality/settings/requirements",
            self.admin,
            data=self._make_requirement_payload(
                f"Copy of {self.requirement['name']}",
                attribute_comparison={"rules": [self.stale_rule]},
            ),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(response.json()["attribute_comparison"], {"rules": [self.stale_rule]})

    def test_cannot_add_rules_for_unknown_attributes(self):
        response = self._patch_request(
            f"/api/quality/settings/requirements/{self.requirement['id']}",
            self.admin,
            data={"attribute_comparison": {"rules": [self.stale_rule, self.unknown_rule]}},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Unknown attribute spec id(s)", response.content.decode())

        response = self._post_request(
            "/api/quality/settings/requirements",
            self.admin,
            data=self._make_requirement_payload(
                f"Unknown attribute {self.requirement['name']}",
                attribute_comparison={"rules": [self.unknown_rule]},
            ),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Unknown attribute spec id(s)", response.content.decode())

    def test_bulk_settings_update_can_add_rules_for_known_deleted_attributes(self):
        # The client can send all the requirements on save, including the stored rules
        # for the deleted attributes, e.g. when a requirement is enabled or copied
        response = self._patch_settings_requirements(
            [
                *(
                    {"id": r["id"], "enabled": not r["enabled"]}
                    for r in self.settings["requirements"]
                    if r["is_base"]
                ),
                {
                    # Keep the existing requirement
                    "id": self.requirement["id"],
                    "attribute_comparison": {"rules": [self.stale_rule]},
                },
                self._make_requirement_payload(
                    f"Copy of {self.requirement['name']}",
                    attribute_comparison={"rules": [self.stale_rule]},
                ),
            ]
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(
            {
                r["name"]: r["attribute_comparison"]
                for r in response.json()["requirements"]
                if not r["is_base"]
            },
            {
                self.requirement["name"]: {"rules": [self.stale_rule]},
                f"Copy of {self.requirement['name']}": {"rules": [self.stale_rule]},
            },
        )

    def test_bulk_settings_update_can_readd_rules_for_known_deleted_attributes(self):
        # A rule can be removed from a requirement and copied in the same request
        response = self._patch_settings_requirements(
            [
                *self._retained_base_requirements(),
                {"id": self.requirement["id"], "attribute_comparison": None},
                self._make_requirement_payload(
                    f"Copy of {self.requirement['name']}",
                    attribute_comparison={"rules": [self.stale_rule]},
                ),
            ]
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def test_bulk_settings_update_cannot_add_rules_for_unknown_attributes(self):
        response = self._patch_settings_requirements(
            [
                *self._retained_base_requirements(),
                self._make_requirement_payload(
                    f"Unknown attribute {self.requirement['name']}",
                    attribute_comparison={"rules": [self.unknown_rule]},
                ),
            ]
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Unknown attribute spec id(s)", response.content.decode())


class TestQualityRequirementSimilarityMetricApi(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        group_admin, _ = Group.objects.get_or_create(name="admin")
        cls.admin = User.objects.create_superuser(username="admin", email="", password="admin")
        cls.admin.groups.add(group_admin)

    def setUp(self):
        super().setUp()

        response = self._post_request(
            "/api/tasks",
            self.admin,
            data={"name": "similarity metrics", "labels": [{"name": "car", "type": "any"}]},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)

        create_image_gt(response.json()["id"])
        response = self._get_request(
            "/api/quality/settings", self.admin, query_params={"task_id": response.json()["id"]}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.settings = response.json()["results"][0]
        self.task_default_base_requirements = {
            r["annotation_type"]: r for r in self.settings["requirements"] if r["is_base"]
        }

    def _create_child_requirement(self, name: str, annotation_type: str, **fields):
        return self._post_request(
            "/api/quality/settings/requirements",
            self.admin,
            data={
                "name": name,
                "settings_id": self.settings["id"],
                "parent_requirement": self.task_default_base_requirements[annotation_type]["id"],
                **fields,
            },
        )

    def test_similarity_metrics_cover_all_base_requirements(self) -> None:
        self.assertEqual(
            set(self.task_default_base_requirements),
            set(models.QualityRequirementAnnotationType),
        )

    def test_requirement_changes_update_task_timestamp(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4877448827
        task = Task.objects.get(pk=self.settings["task_id"])
        settings = task.quality_settings

        def assert_parent_updated(previous):
            task.refresh_from_db()
            settings.refresh_from_db()
            self.assertGreater(task.updated_date, previous)
            self.assertGreaterEqual(task.updated_date, settings.updated_date)

        previous = task.updated_date
        response = self._create_child_requirement("timestamp", "rectangle")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        requirement_id = response.json()["id"]
        assert_parent_updated(previous)

        previous = task.updated_date
        response = self._patch_request(
            f"/api/quality/settings/requirements/{requirement_id}",
            self.admin,
            data={"required_score": 0.8},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        assert_parent_updated(previous)

        previous = task.updated_date
        response = self._delete_request(
            f"/api/quality/settings/requirements/{requirement_id}", self.admin
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT, response.content)
        assert_parent_updated(previous)

    def test_requirement_changes_update_project_timestamp(self) -> None:
        response = self._post_request(
            "/api/projects", self.admin, data={"name": "requirement timestamps"}
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        project = Project.objects.get(pk=response.json()["id"])
        settings = project.quality_settings
        base = settings.requirements.get(annotation_type="rectangle")
        previous = project.updated_date

        response = self._post_request(
            "/api/quality/settings/requirements/bulk",
            self.admin,
            data={
                "settings_id": settings.id,
                "requirements": [{"name": "project timestamp", "parent_requirement": base.id}],
            },
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        project.refresh_from_db()
        settings.refresh_from_db()
        self.assertGreater(project.updated_date, previous)
        self.assertGreaterEqual(project.updated_date, settings.updated_date)

    def test_base_requirement_backfill_does_not_update_task_timestamp(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557
        task = Task.objects.get(pk=self.settings["task_id"])
        settings = task.quality_settings
        settings.requirements.get(annotation_type="cuboid").delete()
        task.refresh_from_db()
        settings.refresh_from_db()
        task_updated_date = task.updated_date
        settings_updated_date = settings.updated_date

        response = self._get_request(f"/api/quality/settings/{settings.pk}", self.admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertIn("cuboid", [r["annotation_type"] for r in response.json()["requirements"]])
        task.refresh_from_db()
        settings.refresh_from_db()
        self.assertEqual(task.updated_date, task_updated_date)
        self.assertGreater(settings.updated_date, settings_updated_date)

    def test_can_use_all_supported_metrics(self):
        for (
            annotation_type,
            metrics,
        ) in models.QualityRequirement.get_supported_similarity_metrics().items():
            if annotation_type not in self.task_default_base_requirements:
                continue
            for metric in metrics:
                with self.subTest(annotation_type=annotation_type, metric=metric):
                    response = self._create_child_requirement(
                        f"{annotation_type}-{metric}", annotation_type, similarity_metric=metric
                    )
                    self.assertEqual(
                        response.status_code, status.HTTP_201_CREATED, response.content
                    )
                    self.assertEqual(response.json()["similarity_metric"], metric)

    def test_cannot_use_unsupported_metrics(self):
        for (
            annotation_type,
            metrics,
        ) in models.QualityRequirement.get_supported_similarity_metrics().items():
            if annotation_type not in self.task_default_base_requirements:
                continue
            for metric in set(models.ShapeSimilarityMetricType).difference(metrics):
                with self.subTest(annotation_type=annotation_type, metric=metric):
                    response = self._create_child_requirement(
                        f"{annotation_type}-{metric}", annotation_type, similarity_metric=metric
                    )
                    self.assertEqual(
                        response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                    )
                    self.assertIn("similarity_metric", response.json())

                    response = self._patch_request(
                        "/api/quality/settings/requirements/"
                        f"{self.task_default_base_requirements[annotation_type]['id']}",
                        self.admin,
                        data={"similarity_metric": metric},
                    )
                    self.assertEqual(
                        response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                    )
                    self.assertIn("similarity_metric", response.json())

    def test_child_requirement_cannot_set_unsupported_parameters(self):
        capabilities = get_backend_capabilities("cuboid")
        assert "compare_groups" not in capabilities.supported_parameters
        assert "cuboid" not in capabilities.threshold_policy_types

        for fields, error_field in (
            ({"match_groups": False}, "match_groups"),
            ({"iou_threshold": {"type": "iou", "mode": "constant", "value": 0.5}}, "iou_threshold"),
        ):
            with self.subTest(fields=fields):
                response = self._create_child_requirement(
                    f"child {error_field}", "cuboid", **fields
                )

                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                )
                self.assertIn(error_field, response.json())

    def test_cannot_save_requirement_with_an_incompatible_stored_metric(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4916570518
        response = self._create_child_requirement("Cuboid quality", "cuboid")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        requirement_id = response.json()["id"]
        models.QualityRequirement.objects.filter(id=requirement_id).update(
            similarity_metric=models.ShapeSimilarityMetricType.BOUNDARY_F
        )
        url = f"/api/quality/settings/requirements/{requirement_id}"

        response = self._patch_request(url, self.admin, data={"enabled": False})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertIn("similarity_metric", response.json())

        response = self._patch_request(
            url, self.admin, data={"enabled": False, "similarity_metric": None}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.json()["effective"]["similarity_metric"], "iou")

    def test_base_requirement_cannot_inherit_metric(self):
        response = self._patch_request(
            "/api/quality/settings/requirements/"
            f"{self.task_default_base_requirements['rectangle']['id']}",
            self.admin,
            data={"similarity_metric": None},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(
            response.json()["similarity_metric"], ["Root requirements cannot inherit."]
        )

    def test_cannot_use_unknown_metric(self):
        response = self._create_child_requirement(
            "unknown metric", "rectangle", similarity_metric="unknown"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(response.json()["similarity_metric"], ['"unknown" is not a valid choice.'])

    def test_child_requirement_inherits_metric(self):
        response = self._create_child_requirement("inherited metric", "rectangle")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertIsNone(response.json()["similarity_metric"])
        self.assertEqual(
            response.json()["effective"]["similarity_metric"],
            self.task_default_base_requirements["rectangle"]["similarity_metric"],
        )

    def test_base_requirement_name_cannot_be_changed(self):
        base = self.task_default_base_requirements["rectangle"]
        url = f"/api/quality/settings/requirements/{base['id']}"
        response = self._patch_request(url, self.admin, data={"name": "Renamed base"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(
            response.json()["name"], ["Base quality requirement names cannot be changed."]
        )
        self.assertEqual(models.QualityRequirement.objects.get(pk=base["id"]).name, base["name"])

        response = self._patch_request(
            url, self.admin, data={"name": base["name"], "enabled": True}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertTrue(response.json()["enabled"])

    def test_custom_requirements_cannot_use_reserved_base_names(self):
        response = self._create_child_requirement("Cars", "rectangle")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        child_id = response.json()["id"]
        for annotation_type in models.QualityRequirementAnnotationType:
            name = models.get_base_requirement_name(annotation_type)
            with self.subTest(name=name):
                response = self._create_child_requirement(name, "rectangle")
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                )
                self.assertEqual(
                    response.json()["name"],
                    ["This name is reserved for a base quality requirement."],
                )
                response = self._patch_request(
                    f"/api/quality/settings/requirements/{child_id}",
                    self.admin,
                    data={"name": name},
                )
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                )
        self.assertEqual(models.QualityRequirement.objects.get(pk=child_id).name, "Cars")

        response = self._patch_request(
            f"/api/quality/settings/requirements/{child_id}", self.admin, data={"name": "Trucks"}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.json()["name"], "Trucks")

    def test_backfill_preserves_a_custom_requirement_with_the_default_base_name(self) -> None:
        settings = models.QualitySettings.objects.get(pk=self.settings["id"])
        settings.requirements.get(annotation_type="cuboid").delete()
        parent_id = self.task_default_base_requirements["rectangle"]["id"]
        # Simulate names accepted before base requirement names were reserved.
        conflicting = settings.requirements.create(
            name="Base cuboid",
            parent_id=parent_id,
            enabled=True,
            target_metric_threshold=0.9,
        )
        settings.requirements.create(name="Base cuboid (2)", parent_id=parent_id)
        before = models.QualityRequirement.objects.filter(pk=conflicting.pk).values().get()
        updated_date = settings.updated_date
        url = f"/api/quality/settings/{settings.pk}"

        response = self._get_request(url, self.admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        requirements = response.json()["requirements"]
        base = next(r for r in requirements if r["annotation_type"] == "cuboid")
        self.assertEqual(base["name"], "Base cuboid (3)")
        self.assertTrue(base["is_base"])
        after = models.QualityRequirement.objects.filter(pk=conflicting.pk).values().get()
        self.assertEqual(after, before)
        settings.refresh_from_db()
        self.assertGreater(settings.updated_date, updated_date)
        updated_date = settings.updated_date
        response = self._get_request(url, self.admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.json()["requirements"], requirements)
        settings.refresh_from_db()
        self.assertEqual(settings.updated_date, updated_date)

        response = self._patch_request(url, self.admin, data={"requirements": requirements})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def test_can_save_pre_upgrade_settings_without_the_cuboid_base_id(self) -> None:
        settings = models.QualitySettings.objects.get(pk=self.settings["id"])
        settings.requirements.get(annotation_type="cuboid").delete()
        parent_id = self.task_default_base_requirements["rectangle"]["id"]
        legacy = settings.requirements.create(name="Base cuboid", parent_id=parent_id)
        payload = {
            "requirements": [
                {"id": row.pk, "name": row.name} for row in settings.requirements.all()
            ]
        }
        url = f"/api/quality/settings/{settings.pk}"

        response = self._put_request(url, self.admin, data=payload)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        requirements = {row["id"]: row for row in response.json()["requirements"]}
        self.assertEqual(requirements[legacy.pk]["name"], "Base cuboid")
        base = next(row for row in requirements.values() if row["annotation_type"] == "cuboid")
        self.assertTrue(base["is_base"])
        self.assertFalse(base["enabled"])

        response = self._put_request(url, self.admin, data=payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertIn(base["id"], [row["id"] for row in response.json()["requirements"]])

    def test_bulk_settings_limit_counts_an_omitted_cuboid_base(self) -> None:
        settings = models.QualitySettings.objects.get(pk=self.settings["id"])
        retained = [
            {"id": row["id"]}
            for row in self.settings["requirements"]
            if row["annotation_type"] != "cuboid"
        ]
        payload = {
            "requirements": [
                *retained,
                {
                    "name": "One too many",
                    "parent_requirement": self.task_default_base_requirements["rectangle"]["id"],
                },
            ]
        }
        limit = len(self.settings["requirements"])

        with override_settings(MAX_QUALITY_REQUIREMENTS_PER_SETTINGS=limit):
            response = self._patch_request(
                f"/api/quality/settings/{settings.pk}", self.admin, data=payload
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertIn("No more than", response.json()["requirements"]["non_field_errors"][0])
        self.assertEqual(settings.requirements.count(), limit)

    def test_bulk_settings_update_cannot_rename_a_base_and_rolls_back_changes(self):
        before = list(
            models.QualityRequirement.objects.filter(settings_id=self.settings["id"])
            .order_by("id")
            .values()
        )
        requirements = [
            {"id": base["id"], "enabled": True} for base in self.settings["requirements"]
        ]
        requirements[1]["name"] = "Renamed base"
        response = self._patch_request(
            f"/api/quality/settings/{self.settings['id']}",
            self.admin,
            data={"requirements": requirements},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(
            list(
                models.QualityRequirement.objects.filter(settings_id=self.settings["id"])
                .order_by("id")
                .values()
            ),
            before,
        )

    def test_bulk_settings_update_cannot_create_a_child_with_a_reserved_name(self):
        response = self._patch_request(
            f"/api/quality/settings/{self.settings['id']}",
            self.admin,
            data={
                "requirements": [
                    *({"id": base["id"]} for base in self.settings["requirements"]),
                    {
                        "name": "Base cuboid",
                        "parent_requirement": self.task_default_base_requirements["rectangle"][
                            "id"
                        ],
                    },
                ]
            },
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertFalse(
            models.QualityRequirement.objects.filter(
                settings_id=self.settings["id"], parent__isnull=False
            ).exists()
        )

    def test_bulk_creation_rejects_reserved_names_in_root_and_nested_children(self):
        parent_id = self.task_default_base_requirements["rectangle"]["id"]
        for requirement in (
            {"name": "Base cuboid", "parent_requirement": parent_id},
            {
                "name": "Cars",
                "parent_requirement": parent_id,
                "children": [{"name": "Base cuboid"}],
            },
        ):
            with self.subTest(requirement=requirement):
                response = self._post_request(
                    "/api/quality/settings/requirements/bulk",
                    self.admin,
                    data={"settings_id": self.settings["id"], "requirements": [requirement]},
                )
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                )
                self.assertIn("This name is reserved", str(response.json()))
                self.assertEqual(
                    models.QualityRequirement.objects.filter(
                        settings_id=self.settings["id"]
                    ).count(),
                    len(models.QualityRequirementAnnotationType),
                )
