# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json

from rest_framework import status

from cvat.apps.engine.tests.test_rest_api import create_db_users
from cvat.apps.engine.tests.utils import ApiTestBase


class JsonLogicFilterTest(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls, primary=False, extra=False)

    def _get_jobs(self, rules):
        return self._get_request(
            "/api/jobs", self.admin, query_params={"filter": json.dumps(rules)}
        )

    def test_can_apply_valid_filter(self):
        for rules in [
            {"and": [{"==": [{"var": "task_name"}, "a"]}, {">": [{"var": "id"}, 1]}]},
            {"or": [{"==": [{"var": "task_name"}, "a"]}, {"==": [{"var": "task_name"}, "b"]}]},
            {"or": [{"var": "task_name"}]},
            {"!": {"==": [{"var": "task_name"}, "a"]}},
            {"!!": {"var": "assignee"}},
            {"var": "stage"},  # a term that matches a model field
            {"var": "task_name"},  # the lookup field differs from the term
            {"==": [{"var": "task_name"}, "a"]},
            {"<": [{"var": "id"}, 5]},
            {"in": [{"var": "id"}, [1, 2]]},
            {"in": [{"var": "id"}, []]},
            {"in": ["a", {"var": "task_name"}]},
            {"in": [5, {"var": "task_name"}]},
            {"<=": [{"var": "id"}, 5]},
            {"<=": [1, {"var": "id"}, 5]},
        ]:
            with self.subTest(rules=rules):
                response = self._get_jobs(rules)

                self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_cannot_apply_invalid_filter(self):
        for rules, expected_message in [
            ([{"var": "task_name"}], "expected a non-empty dict value"),
            ({"and": []}, "operation 'and' requires a non-empty list argument"),
            ({"and": [5]}, "operation 'and' requires a non-empty dict argument"),
            ({"or": []}, "operation 'or' requires a non-empty list argument"),
            ({"or": {"var": "task_name"}}, "operation 'or' requires a non-empty list argument"),
            ({"!": []}, "operation '!' requires a non-empty dict argument"),
            ({"!!": []}, "operation '!!' requires a non-empty dict argument"),
            ({"var": 5}, "'var' requires a non-empty string value, got '5' of type 'int'"),
            ({"var": "segment"}, "term 'segment' is not supported"),  # a model field
            ({"==": 5}, "operation '==' requires a non-empty list argument"),
            (
                {"and": [{"==": ["demo", {"var": "task_name"}]}]},
                'operation \'==\' requires a {"var": "<name>"} object at position 0',
            ),
            (
                {"==": [{"var": 5}, "a"]},
                'operation \'==\' requires a {"var": "<name>"} object at position 0',
            ),
            ({"==": [{"var": "owner"}, "a"]}, "term 'owner' is not supported"),
            ({"in": [{"var": "id"}]}, "operation 'in' requires 2 arguments"),
            (
                {"in": ["a", "b"]},
                'operation \'in\' requires a {"var": "<name>"} object at positions 0 or 1',
            ),
            ({"in": [{"var": "id"}, 5]}, "operation 'in' requires a list argument"),
            (
                {"in": [{"var": "id"}, {"var": "task_name"}]},
                "operation 'in' requires a list argument",
            ),
            (
                {"in": [["a"], {"var": "task_name"}]},
                "operation 'in' expects the first argument to be a string or a number",
            ),
            (
                {"in": [True, {"var": "task_name"}]},
                "operation 'in' expects the first argument to be a string or a number",
            ),
            (
                {"in": [None, {"var": "task_name"}]},
                "operation 'in' expects the first argument to be a string or a number",
            ),
            ({"<=": [{"var": "id"}]}, "operation '<=' requires 2 or 3 arguments"),
            (
                {"<=": [{"var": "id"}, 1, 5]},
                'operation \'<=\' requires a {"var": "<name>"} object at position 1',
            ),
            ({"!=": [{"var": "task_name"}, "a"]}, "operation '!=' with arguments"),
        ]:
            with self.subTest(rules=rules):
                response = self._get_jobs(rules)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(expected_message, str(response.data[0]))
