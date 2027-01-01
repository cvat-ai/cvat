# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from django.db import migrations

BATCH_SIZE = 1000


# The functions below repeat the attribute validation rules of the server API
# as they are at the time of this migration.
def _split_values(values: str) -> list[str]:
    return values.split("\n") if values else []


def _is_valid_default_value(input_type: str, value: str, values: str) -> bool:
    if input_type == "text":
        return True
    if input_type == "checkbox":
        return value.lower() in {"true", "false"}
    if input_type == "number":
        attr_values = _split_values(values)
        try:
            return float(attr_values[0]) <= float(value) <= float(attr_values[1])
        except (IndexError, ValueError):
            return False
    return value in _split_values(values)


def _get_implicit_default_value(input_type: str, values: str) -> str:
    attr_values = _split_values(values)
    if attr_values:
        return attr_values[0]
    if input_type == "checkbox":
        return "false"
    return ""


def fix_invalid_default_values(apps, schema_editor):
    AttributeSpec = apps.get_model("engine", "AttributeSpec")

    updated_attrs = []
    for attr in (
        AttributeSpec.objects.exclude(input_type="text")
        .only("id", "input_type", "default_value", "values")
        .order_by("id")
        .iterator(chunk_size=BATCH_SIZE)
    ):
        if _is_valid_default_value(attr.input_type, attr.default_value, attr.values):
            continue

        new_default_value = _get_implicit_default_value(attr.input_type, attr.values)
        if not _is_valid_default_value(attr.input_type, new_default_value, attr.values):
            # The attribute has no valid values, e.g. a select attribute without values
            continue

        attr.default_value = new_default_value
        updated_attrs.append(attr)

        if len(updated_attrs) == BATCH_SIZE:
            AttributeSpec.objects.bulk_update(updated_attrs, ["default_value"])
            updated_attrs.clear()

    AttributeSpec.objects.bulk_update(updated_attrs, ["default_value"])


class Migration(migrations.Migration):
    dependencies = [("engine", "0112_issue_metadata")]

    operations = [
        # The replaced values were invalid and are not restored
        migrations.RunPython(fix_invalid_default_values, migrations.RunPython.noop),
    ]
