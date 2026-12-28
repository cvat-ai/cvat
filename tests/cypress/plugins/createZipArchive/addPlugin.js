// Copyright (C) 2020-2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

/* eslint-disable
    security/detect-non-literal-fs-filename,
    no-use-before-define
*/

exports.createZipArchive = createZipArchive;

const { pipeline } = require('node:stream/promises');
const archiver = require('archiver');
const fs = require('fs-extra');

async function createZipArchive(args) {
    const { directoryToArchive, archivePath } = args;
    const { level } = args;
    const output = fs.createWriteStream(archivePath);
    const archive = archiver('zip', {
        gzip: true,
        zlib: { level },
    });

    const write = pipeline(archive, output);
    archive.directory(`${directoryToArchive}/`, false);

    await Promise.all([write, archive.finalize()]);
    return true;
}
