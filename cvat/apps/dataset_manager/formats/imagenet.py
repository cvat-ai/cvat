# Copyright (C) 2020-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import os.path as osp
import zipfile
from collections.abc import Iterator
from glob import glob

from datumaro.components.annotation import AnnotationType
from datumaro.components.dataset import Dataset
from datumaro.components.dataset_base import DatasetItem
from datumaro.components.transformer import Transform
from datumaro.plugins.data_formats.imagenet import ImagenetPath
from datumaro.plugins.transforms import Rename

from cvat.apps.dataset_manager.bindings import GetCVATDataExtractor, import_dm_annotations
from cvat.apps.dataset_manager.util import make_zip_archive

from .registry import dm_env, exporter, importer


class RemoveImageDirs(Transform):
    """
    Remove directories from image names, because directories are labels in the ImageNet format.
    The resulting names are unique among the images with the same label.
    """

    def __iter__(self) -> Iterator[DatasetItem]:
        used_names = set()

        for item in self._extractor:
            labels = [
                ann.label for ann in item.annotations if ann.type == AnnotationType.label
            ] or [None]
            # The exporter replaces the separator in names
            original_name = osp.basename(item.id).replace(ImagenetPath.SEP_TOKEN, "_")

            name = original_name
            duplicate_count = 0
            while any((label, name) in used_names for label in labels):
                duplicate_count += 1
                name = f"{original_name}_{duplicate_count}"
            used_names.update((label, name) for label in labels)

            # The exporter only uses the name, but item ids must be unique in the dataset
            yield self.wrap_item(item, id=f"{labels[0]}{ImagenetPath.SEP_TOKEN}{name}")


@exporter(name="ImageNet", ext="ZIP", version="1.0")
def _export(dst_file, temp_dir, instance_data, save_images=False):
    with GetCVATDataExtractor(instance_data, include_images=save_images) as extractor:
        dataset = Dataset.from_extractors(extractor, env=dm_env)
        if save_images:
            dataset.transform(RemoveImageDirs)
            dataset.export(temp_dir, "imagenet", save_media=save_images)
        else:
            dataset.export(temp_dir, "imagenet_txt", save_media=save_images)

    make_zip_archive(temp_dir, dst_file)


@importer(name="ImageNet", ext="ZIP", version="1.0")
def _import(src_file, temp_dir, instance_data, load_data_callback=None, **kwargs):
    zipfile.ZipFile(src_file).extractall(temp_dir)

    # We do not run detect_dataset before import because the Imagenet format
    # has problem with the dataset detection in case of empty annotation file(s)
    # Details in: https://github.com/cvat-ai/datumaro/issues/43
    if glob(osp.join(temp_dir, "*.txt")):
        dataset = Dataset.import_from(temp_dir, "imagenet_txt", env=dm_env)
    else:
        dataset = Dataset.import_from(temp_dir, "imagenet", env=dm_env)
        # Rename dataset items from "label:name" to "label/name" for frame matching to work
        dataset = dataset.transform(Rename, regex="|([^:]+):(.*)|\\1/\\2|")
        if load_data_callback is not None:
            load_data_callback(dataset, instance_data)
    import_dm_annotations(dataset, instance_data)
