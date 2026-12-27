// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { defaultTaskSpec } from '../../support/default-specs';

function dragMarker(id, view, dx, dy, cancel = false, label = false) {
    const selector = label ? `#cvat-hidden-issue-label-${id}-${view}` :
        `.cvat-canvas3d-issue-region[data-issue-id="${id}"][data-view="${view}"]`;
    return cy.get(selector).should('be.visible').then(($marker) => {
        const rect = $marker[0].getBoundingClientRect();
        const from = { clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2 };
        const options = {
            eventConstructor: 'PointerEvent', pointerId: 1, button: 0, isPrimary: true,
        };
        cy.wrap($marker).trigger('pointerdown', { ...options, ...from });
        cy.get('body').trigger('pointermove', {
            ...options, clientX: from.clientX + dx, clientY: from.clientY + dy,
        });
        if (cancel) cy.get('body').type('{esc}');
        cy.get('body').trigger('pointerup', {
            ...options, clientX: from.clientX + dx, clientY: from.clientY + dy,
        });
    });
}

function afterRender(canvas, callback) {
    return new Cypress.Promise((resolve, reject) => {
        const { scene } = canvas;
        const previous = scene.onAfterRender;
        scene.onAfterRender = (renderer, renderedScene, camera) => {
            scene.onAfterRender = previous;
            try {
                previous.call(scene, renderer, renderedScene, camera);
                resolve(callback(camera));
            } catch (error) {
                reject(error);
            }
        };
    });
}

function getClientPoint(point, bounds) {
    return {
        clientX: bounds.left + ((point.x + 1) / 2) * bounds.width,
        clientY: bounds.top + ((1 - point.y) / 2) * bounds.height,
    };
}

function uncoveredCanvasPoint(canvas, points) {
    return points.find(({ clientX, clientY }) => canvas.ownerDocument.elementFromPoint(clientX, clientY) === canvas);
}

function getResizeHandles(view) {
    return cy.get(`.cvat-canvas3d-${view}view canvas`).should(([canvas]) => {
        expect(canvas.scene.getObjectByName('2DResizeHelper_0'), 'canvas resize handles').to.exist;
    });
}

function resizeHandlePoint(canvas) {
    return afterRender(canvas, (camera) => {
        const bounds = canvas.getBoundingClientRect();
        const points = [];
        canvas.scene.traverse((object) => {
            if (!object.isSprite || !object.name.startsWith('2DResizeHelper_')) return;
            const point = object.getWorldPosition(object.position.clone()).project(camera);
            if (Math.abs(point.z) <= 1) points.push(getClientPoint(point, bounds));
        });
        const point = uncoveredCanvasPoint(canvas, points);
        expect(point, 'an uncovered resize handle').to.exist;
        return point;
    });
}

function resizeIssueRegion(view, dx, dy, cancel = false) {
    return getResizeHandles(view).then(([canvas]) => (
        resizeHandlePoint(canvas).then((from) => ({ canvas, from }))
    )).then(({ canvas, from }) => {
        const pointer = {
            eventConstructor: 'PointerEvent', pointerId: 1, button: 0, isPrimary: true,
        };
        const to = { clientX: from.clientX + dx, clientY: from.clientY + dy };
        cy.wrap(canvas).trigger('pointerdown', { ...pointer, ...from });
        cy.get('body').trigger('pointermove', { ...pointer, ...to });
        if (cancel) cy.get('body').type('{esc}');
        cy.get('body').trigger('pointerup', { ...pointer, ...to });
    });
}

function cuboidClickPoints(mesh, camera, bounds) {
    const center = mesh.getWorldPosition(mesh.position.clone());
    const vertices = mesh.geometry.attributes.position;
    return [center, ...Array.from({ length: vertices.count }, (_, index) => (
        center.clone().fromBufferAttribute(vertices, index).applyMatrix4(mesh.matrixWorld).lerp(center, 0.3)
    ))].map((point) => getClientPoint(point.project(camera), bounds));
}

function issueCuboidBodyPoint(canvas, id) {
    return afterRender(canvas, (camera) => {
        const mesh = canvas.scene.getObjectByName(`cvat-issue-cuboid-${id}`);
        const bounds = canvas.getBoundingClientRect();
        const point = uncoveredCanvasPoint(canvas, cuboidClickPoints(mesh, camera, bounds));
        expect(point, 'issue cuboid has an uncovered location').to.exist;
        const { clientX, clientY } = point;
        const x = clientX - bounds.left;
        const y = clientY - bounds.top;
        return {
            canvas, x, y, clientX, clientY,
        };
    });
}

function checkIssueCuboidFit(issueId) {
    ['top', 'side', 'front'].forEach((view) => {
        cy.get(`.cvat-canvas3d-${view}view canvas`).then(([canvas]) => afterRender(canvas, (camera) => {
            const mesh = canvas.scene.getObjectByName(`cvat-issue-cuboid-${issueId}`);
            const center = mesh.getWorldPosition(mesh.position.clone()).project(camera);
            expect(center.x, `${view} center x`).to.be.closeTo(0, 1e-6);
            expect(center.y, `${view} center y`).to.be.closeTo(0, 1e-6);
            const vertices = mesh.geometry.attributes.position;
            const vertex = mesh.position.clone();
            for (let index = 0; index < vertices.count; index++) {
                vertex.fromBufferAttribute(vertices, index).applyMatrix4(mesh.matrixWorld).project(camera);
                expect(Math.max(Math.abs(vertex.x), Math.abs(vertex.y), Math.abs(vertex.z))).to.be.at.most(1);
            }
        }));
    });
}

function orthographicCameraPose(view) {
    return cy.get(`.cvat-canvas3d-${view}view canvas`).then(([canvas]) => afterRender(canvas, (camera) => ({
        position: camera.position.toArray(),
        zoom: camera.zoom,
    })));
}

function viewSnapshot(canvas, serverId, view = 'perspective', position) {
    return afterRender(canvas, (camera) => {
        const object = canvas.getDrawnObjects().find((item) => item.state.serverID === serverId);
        const mesh = object.cuboid[view];
        const anchor = position ? mesh.position.clone().fromArray(position) :
            mesh.getWorldPosition(mesh.position.clone());
        const projected = anchor.clone().project(camera);
        const rect = canvas.getBoundingClientRect();
        return {
            rotation: camera.quaternion.toArray(),
            position: camera.position.toArray(),
            up: camera.up.toArray(),
            zoom: camera.zoom,
            localPoint: mesh.worldToLocal(anchor).toArray(),
            clipDepth: projected.z,
            clickPoints: cuboidClickPoints(mesh, camera, rect),
            point: getClientPoint(projected, rect),
        };
    });
}

function settledPerspectiveSnapshot(canvas, serverId) {
    const deadline = performance.now() + Cypress.config('defaultCommandTimeout');
    let previous;
    const capture = () => viewSnapshot(canvas, serverId).then((snapshot) => {
        const pose = [...snapshot.position, ...snapshot.rotation, snapshot.zoom];
        const delta = previous ? Math.max(...pose.map((value, index) => Math.abs(value - previous[index]))) : Infinity;
        if (delta < 1e-7) return snapshot;
        if (performance.now() >= deadline) throw new Error(`Perspective did not settle: ${delta}`);
        previous = pose;
        return capture();
    });
    return capture();
}

function viewCloudPoint(canvas, view = 'perspective') {
    return afterRender(canvas, (camera) => {
        const bounds = canvas.getDrawnObjects().filter(({ cuboid }) => cuboid[view].visible)
            .map(({ cuboid }) => {
                const mesh = cuboid[view];
                const vertices = mesh.geometry.attributes.position;
                const projected = Array.from({ length: vertices.count }, (_, index) => (
                    mesh.position.clone().fromBufferAttribute(vertices, index)
                        .applyMatrix4(mesh.matrixWorld).project(camera)
                ));
                return {
                    left: Math.min(...projected.map((point) => point.x)) - 0.03,
                    right: Math.max(...projected.map((point) => point.x)) + 0.03,
                    top: Math.min(...projected.map((point) => point.y)) - 0.03,
                    bottom: Math.max(...projected.map((point) => point.y)) + 0.03,
                };
            });
        const cloud = canvas.scene.children.find((child) => child.isPoints && child.visible);
        const vertices = cloud.geometry.attributes.position;
        const rect = canvas.getBoundingClientRect();
        for (let index = 0; index < vertices.count; index++) {
            const point = cloud.position.clone().fromBufferAttribute(vertices, index)
                .applyMatrix4(cloud.matrixWorld).project(camera);
            if (Math.abs(point.x) < 0.75 && Math.abs(point.y) < 0.75 && Math.abs(point.z) <= 1 &&
                !bounds.some((box) => point.x >= box.left && point.x <= box.right &&
                    point.y >= box.top && point.y <= box.bottom)) {
                const location = getClientPoint(point, rect);
                if (canvas.ownerDocument.elementFromPoint(location.clientX, location.clientY) !== canvas) continue;
                return location;
            }
        }
        throw new Error('No visible cloud point outside the cuboids');
    });
}

function clickReviewPoint(canvas, point) {
    const rect = canvas.getBoundingClientRect();
    const x = point.clientX - rect.left;
    const y = point.clientY - rect.top;
    cy.wrap(canvas).trigger('mousedown', x, y, { ...point, button: 0, buttons: 1 });
    cy.wrap(canvas).trigger('mouseup', x, y, { ...point, button: 0, buttons: 0 });
    cy.wrap(canvas).trigger('click', x, y, { ...point, button: 0, detail: 1 });
}

function checkSimpleIssueForm() {
    cy.get('.cvat-create-issue-dialog').should('be.visible');
    cy.get('.cvat-create-issue-dialog input').should('have.length', 1);
}

function activatePointIssueTool() {
    const control = '.cvat-issue-point-control';
    cy.get(control).should('not.have.class', 'cvat-disabled-canvas-control').then(($control) => {
        if ($control.attr('aria-pressed') !== 'true') cy.wrap($control).click();
    });
    cy.get(control).should('have.attr', 'aria-pressed', 'true');
}

function placeCloudIssuePoint(view = 'top') {
    const pane = view === 'perspective' ? view : `${view}view`;
    cy.get(`.cvat-canvas3d-${pane} canvas`).then(($canvas) => (
        viewCloudPoint($canvas[0], view).then((point) => ({ canvas: $canvas[0], point }))
    )).then(({ canvas, point }) => { clickReviewPoint(canvas, point); });
}

function rightClickCuboid(serverId, view = 'perspective') {
    const pane = `.cvat-canvas3d-${view === 'perspective' ? view : `${view}view`} canvas`;
    return cy.get(pane).should(($canvas) => {
        const objects = $canvas[0].getDrawnObjects();
        expect(serverId === undefined ? objects.length > 0 : objects.some(({ state }) => state.serverID === serverId),
            'context-menu annotations are rendered').to.equal(true);
    }).then(($canvas) => {
        const canvas = $canvas[0];
        const activeItem = canvas.ownerDocument.querySelector('.cvat-objects-sidebar-state-active-item');
        const clientId = activeItem ? Number(activeItem.id.split('-').pop()) : null;
        const objects = canvas.getDrawnObjects();
        const object = serverId === undefined ? objects.find(({ state }) => state.clientID === clientId) || objects[0] :
            objects.find(({ state }) => state.serverID === serverId);
        expect(object, 'context-menu cuboid is loaded').to.exist;
        return viewSnapshot(canvas, object.state.serverID, view).then(({ clickPoints }) => ({
            canvas,
            point: uncoveredCanvasPoint(canvas, clickPoints),
        }));
    }).then(({ canvas, point }) => {
        expect(point, 'cuboid has an uncovered location to right-click').to.exist;
        const rect = canvas.getBoundingClientRect();
        cy.wrap(canvas).trigger('contextmenu', point.clientX - rect.left, point.clientY - rect.top, {
            ...point, button: 2,
        });
    });
}

function rotateScene(canvas, origin, returnToOrigin = false) {
    const pointer = {
        eventConstructor: 'PointerEvent', pointerId: 1, pointerType: 'mouse', button: 0, isPrimary: true,
    };
    const bounds = canvas.getBoundingClientRect();
    const x = origin.clientX - bounds.left;
    const y = origin.clientY - bounds.top;
    const destination = { clientX: origin.clientX + 60, clientY: origin.clientY + 30 };
    cy.wrap(canvas).trigger('pointerdown', x, y, { ...pointer, ...origin, buttons: 1 });
    cy.wrap(canvas).trigger('mousedown', x, y, { ...origin, button: 0, buttons: 1 });
    [destination, ...(returnToOrigin ? [origin] : [])].forEach((position) => {
        cy.get('body').trigger('pointermove', { ...pointer, ...position, buttons: 1 });
        cy.get('body').trigger('mousemove', { ...position, buttons: 1 });
    });
    const end = returnToOrigin ? origin : destination;
    cy.get('body').trigger('pointerup', { ...pointer, ...end, buttons: 0 });
    cy.get('body').trigger('mouseup', { ...end, button: 0, buttons: 0 });
    cy.then(() => {
        // Moving the camera can bring an issue label under the release position.
        // A browser only sends the resulting click to the canvas when it is still the target.
        if (canvas.ownerDocument.elementFromPoint(end.clientX, end.clientY) === canvas) {
            const rect = canvas.getBoundingClientRect();
            cy.wrap(canvas).trigger('click', end.clientX - rect.left, end.clientY - rect.top, {
                ...end, button: 0, detail: 1,
            });
        }
    });
}

context('3D spatial review', { browser: '!firefox' }, () => {
    let taskId;
    let jobId;
    let firstIssueId;

    function createIssue(message) {
        activatePointIssueTool();
        placeCloudIssuePoint();
        cy.get('.cvat-create-issue-dialog').should('be.visible').within(() => {
            cy.get('#issue_description').type(message);
            cy.intercept('POST', '/api/issues**').as('create3dIssue');
            cy.contains('button', 'Submit').click();
        });
        return cy.wait('@create3dIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            expect(response.body.position).to.have.length(3);
            expect(response.body.position.every(Number.isFinite)).to.equal(true);
            return response.body.id;
        });
    }

    function seedCuboid(points) {
        return cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => cy.getCookie('csrftoken').then((cookie) => (
            cy.request({
                method: 'PATCH',
                url: `/api/jobs/${jobId}/annotations?action=create`,
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    shapes: [{
                        type: 'cuboid',
                        frame: 0,
                        label_id: body.results[0].id,
                        points,
                        attributes: [],
                        occluded: false,
                        z_order: 0,
                        rotation: 0,
                    }],
                    tracks: [],
                    tags: [],
                },
            }).then(({ body: annotations }) => annotations.shapes[0].id)
        )));
    }

    before(() => {
        cy.prepareUserSession();
        const { taskSpec, dataSpec } = defaultTaskSpec({
            taskName: '3D spatial review regression',
            labelName: 'car',
            attributes: [
                { name: 'visibility', type: 'Text', values: 'unknown' },
                { name: 'condition', type: 'Text', values: 'unknown' },
            ],
            serverFiles: ['test_canvas3d.zip'],
        });
        taskSpec.labels.push({ name: 'car without attributes', type: 'cuboid', attributes: [] });
        cy.headlessCreateTask(taskSpec, dataSpec).then((result) => {
            taskId = result.taskId;
            [jobId] = result.jobIds;
        });
    });

    beforeEach(() => {
        cy.getCookie('csrftoken').then((cookie) => {
            const headers = { 'X-CSRFToken': cookie.value };
            cy.request({
                method: 'DELETE', url: `/api/jobs/${jobId}/annotations`, headers,
            });
            cy.request(`/api/issues?job_id=${jobId}&page_size=100`).then(({ body }) => {
                body.results.forEach(({ id }) => cy.request({
                    method: 'DELETE', url: `/api/issues/${id}`, headers,
                }));
            });
        });
    });

    after(() => {
        if (taskId) cy.headlessDeleteTask(taskId);
    });

    it('supports the 3D issue lifecycle, persistence, navigation and visibility', () => {
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.get('.cvat-workspace-selector').should('have.text', 'Review');
        cy.get('.cvat-draw-cuboid-control').should('not.exist');

        // Empty background cannot establish a 3D location.
        cy.get('body').type('n');
        activatePointIssueTool();
        cy.get('.cvat-canvas3d-perspective canvas').click(50, 50);
        cy.get('.cvat-create-issue-dialog').should('not.exist');

        createIssue('Check this point cloud boundary').then((id) => {
            firstIssueId = id;
            cy.get('.cvat-canvas3d-issues .cvat-hidden-issue-label').should('have.length', 4);
            cy.get(`#cvat-hidden-issue-label-${id}-perspective`)
                .should('contain.text', 'Check this point cloud boundary').click();
            cy.contains('[role="tab"]', 'Objects').should('have.attr', 'aria-selected', 'true');
            cy.get('.ant-modal').should('not.exist');
            cy.get('.cvat-objects-sidebar').find('.cvat-issue-dialog').should('not.exist');
            cy.get('.cvat-issue-dialog').within(() => {
                cy.get('input').type('Checked in the side view');
                cy.intercept('POST', '/api/comments**').as('comment3dIssue');
                cy.contains('button', 'Comment').click();
                cy.wait('@comment3dIssue').its('response.statusCode').should('equal', 201);
                cy.contains('Checked in the side view').should('be.visible');
                cy.intercept('PATCH', `/api/issues/${id}`).as('resolve3dIssue');
                cy.contains('button', 'Resolve').click();
                cy.wait('@resolve3dIssue');
            });
            cy.get('.cvat-issue-dialog').should('not.exist');
        });

        cy.reload();
        cy.contains('[role="tab"]', 'Issues').click();
        cy.get('.cvat-hidden-issue-resolved-indicator').should('have.length', 4);
        cy.then(() => {
            const item = `#cvat-objects-sidebar-issue-item-${firstIssueId}`;
            const markers = `.cvat-canvas3d-issue-region[data-issue-id="${firstIssueId}"]`;
            cy.get(markers).should('have.length', 4).and('not.be.visible');
            cy.get(item).trigger('mouseover');
            cy.get(markers).each(($marker) => cy.wrap($marker).should('be.visible'));
            cy.get('.cvat-issue-dialog').should('not.exist');
            cy.get(item).trigger('mouseout');
            cy.get(markers).should('not.be.visible');
            cy.get(item).click();
        });
        cy.get('.cvat-issue-dialog').within(() => {
            cy.contains('Checked in the side view').should('be.visible');
            cy.contains('button', 'Reopen').click();
            cy.contains('button', 'Resolve').should('be.visible');
        });
        cy.goCheckFrameNumber(2);
        createIssue('Check this later frame');
        cy.contains('[role="tab"]', 'Issues').click();
        cy.get('.cvat-issues-sidebar-previous-frame').click();
        cy.checkFrameNum(0);
        cy.get('.cvat-issues-sidebar-next-frame').click();
        cy.checkFrameNum(2);
        cy.get('.cvat-issues-sidebar-shown-issues').click();
        cy.get('.cvat-canvas3d-issues .cvat-hidden-issue-label').should('not.exist');
        cy.get('.cvat-objects-sidebar-issue-item').should('have.length', 1);
        cy.get('.cvat-issues-sidebar-hidden-issues').click();
        cy.get('.cvat-canvas3d-issues .cvat-hidden-issue-label').should('have.length', 4);
        cy.get('.cvat-objects-sidebar-issue-item').click();
        cy.get('.cvat-issue-dialog').contains('button', 'Resolve').click();
        cy.get('.cvat-issues-sidebar-hidden-resolved-status').click();
        cy.get('.cvat-canvas3d-issues .cvat-hidden-issue-label').should('not.exist');
        cy.get('.cvat-objects-sidebar-issue-item').should('have.length', 1);
        cy.get('.cvat-issues-sidebar-previous-frame').click();
        cy.checkFrameNum(0);
        cy.get('.cvat-issues-sidebar-next-frame').should('have.css', 'pointer-events', 'none');
        cy.changeWorkspace('Standard 3D');
        cy.get('.cvat-draw-cuboid-control').should('exist');
        cy.get('.cvat-objects-sidebar-issue-item').should('have.length', 1);
    });

    it('creates independent cuboid regions and persists moves and resizes without changing annotations', () => {
        let issueId;
        let annotations;
        let position;
        let releaseResponse;
        let manualCamera;
        const views = ['top', 'side', 'front'];
        const zoomByView = {};
        const checkZoom = () => {
            views.forEach((view) => {
                orthographicCameraPose(view).then(({ zoom }) => {
                    expect(zoom, `${view} zoom`).to.equal(zoomByView[view]);
                });
            });
        };
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.request(`/api/jobs/${jobId}/annotations`).then(({ body }) => { annotations = body; });
        cy.get('.cvat-issue-point-control').should('be.visible');
        cy.get('.cvat-issue-cuboid-control').should('not.have.class', 'cvat-disabled-canvas-control').click();
        cy.get('.cvat-issue-cuboid-control').should('have.class', 'cvat-active-canvas-control');
        cy.get('.cvat-issue-point-control').should('not.have.class', 'cvat-active-canvas-control');
        cy.get('.cvat-canvas3d-perspective canvas').trigger('mousemove', 200, 150);
        cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            expect($canvas[0].scene.getObjectByName('drawTemplate')).to.exist;
        });
        cy.get('.cvat-canvas3d-perspective canvas').dblclick(200, 150);
        checkSimpleIssueForm();
        cy.get('#issue_description').type('Review this missing object region');
        resizeIssueRegion('top', 18, 14);
        cy.intercept('POST', '/api/issues**').as('createCuboidIssue');
        cy.get('.cvat-create-issue-dialog-submit-button').click();
        cy.wait('@createCuboidIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            issueId = response.body.id;
            position = response.body.position;
            expect(position).to.have.length(16);
            expect(position.slice(6, 9)).not.to.deep.equal([1, 1, 1]);
        });
        ['perspective', 'topview', 'sideview', 'frontview'].forEach((view) => {
            cy.get(`.cvat-canvas3d-${view} canvas`).should(($canvas) => {
                expect($canvas[0].scene.getObjectByName(`cvat-issue-cuboid-${issueId}`)).to.exist;
            }).then(($canvas) => issueCuboidBodyPoint($canvas[0], issueId))
                .then(({ canvas, x, y }) => cy.wrap(canvas).click(x, y, { scrollBehavior: false }));
            if (view === 'perspective') {
                cy.get('.cvat-issue-dialog').should('not.exist');
            } else {
                cy.get('.cvat-issue-dialog').should('contain.text', 'Review this missing object region');
                const pane = view.replace('view', '');
                cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-${pane}`).should('be.visible'));
                getResizeHandles(pane);
                cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
                cy.get('.cvat-issue-dialog').should('not.exist');
            }
        });
        cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-perspective`).click());
        cy.get('.cvat-issue-dialog').should('contain.text', 'Review this missing object region');
        cy.then(() => checkIssueCuboidFit(issueId));
        views.forEach((view) => {
            orthographicCameraPose(view).then(({ zoom: fittedZoom }) => {
                cy.get(`.cvat-canvas3d-${view}view canvas`).trigger('wheel', 12, 40, { deltaY: 100 });
                orthographicCameraPose(view).then(({ zoom }) => {
                    expect(zoom, `${view} manual zoom`).to.be.lessThan(fittedZoom);
                    zoomByView[view] = zoom;
                });
            });
        });
        cy.then(() => cy.intercept({ method: 'PATCH', url: `/api/issues/${issueId}`, times: 1 }, (
            (request) => request.continue(() => new Cypress.Promise((resolve) => { releaseResponse = resolve; }))
        )).as('moveCuboidIssue'));
        cy.then(() => dragMarker(issueId, 'top', 18, 12, false, true));
        cy.wrap(null).should(() => expect(releaseResponse).to.be.a('function'));
        checkZoom();
        cy.get('.cvat-canvas3d-topview canvas').trigger('wheel', 12, 40, { deltaY: 100 });
        orthographicCameraPose('top').then((pose) => {
            expect(pose.zoom).to.be.lessThan(zoomByView.top);
            zoomByView.top = pose.zoom;
            manualCamera = pose;
        });
        cy.then(() => releaseResponse());
        cy.wait('@moveCuboidIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(200);
            expect(response.body.position.slice(3)).to.deep.equal(position.slice(3));
            expect(response.body.position.slice(0, 3)).not.to.deep.equal(position.slice(0, 3));
            position = response.body.position;
        });
        cy.get('.cvat-canvas3d-issues-dragging').should('not.exist');
        orthographicCameraPose('top').then((pose) => expect(pose).to.deep.equal(manualCamera));
        checkZoom();
        cy.then(() => cy.intercept('PATCH', `/api/issues/${issueId}`).as('editCuboidIssue'));
        views.forEach((view) => {
            resizeIssueRegion(view, 12, 10);
            cy.wait('@editCuboidIssue').then(({ response }) => {
                expect(response.statusCode).to.equal(200);
                expect(response.body.position.slice(6, 9)).not.to.deep.equal(position.slice(6, 9));
                expect(response.body.position.slice(6, 9).every((value) => value > 0)).to.equal(true);
                position = response.body.position;
            });
            cy.get('.cvat-canvas3d-issues-dragging').should('not.exist');
            checkZoom();
        });
        resizeIssueRegion('side', 12, 12, true);
        cy.then(() => cy.request(`/api/issues/${issueId}`).then(({ body }) => {
            expect(body.position).to.deep.equal(position);
        }));
        cy.then(() => cy.intercept({ method: 'PATCH', url: `/api/issues/${issueId}`, times: 1 }, {
            statusCode: 403, body: { detail: 'Test rejected resize' },
        }).as('rejectedResize'));
        resizeIssueRegion('top', 12, 12);
        cy.wait('@rejectedResize');
        cy.contains('Could not move the issue').should('be.visible');
        cy.get('.cvat-canvas3d-topview canvas').should(([canvas]) => {
            const cuboid = canvas.scene.getObjectByName(`cvat-issue-cuboid-${issueId}`);
            expect(cuboid.position.toArray()).to.deep.equal(position.slice(0, 3));
            expect(cuboid.scale.toArray()).to.deep.equal(position.slice(6, 9));
        });
        cy.reload();
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-dialog').should('contain.text', 'Review this missing object region');
        ['top', 'side', 'front'].forEach(getResizeHandles);
        cy.then(() => cy.request(`/api/issues/${issueId}`).then(({ body }) => {
            expect(body.position).to.deep.equal(position);
        }));

        cy.changeWorkspace('Standard 3D');
        cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-top`).should('be.visible')
            .and('not.have.class', 'cvat-issue-label-draggable').click());
        cy.get('.cvat-issue-dialog').should('contain.text', 'Review this missing object region');
        ['top', 'side', 'front'].forEach((view) => {
            cy.get(`.cvat-canvas3d-${view}view canvas`).should(([canvas]) => {
                expect(canvas.scene.getObjectByName(`cvat-issue-cuboid-${issueId}`)).to.exist;
                expect(canvas.scene.getObjectByName('2DResizeHelper_0')).not.to.exist;
            });
        });
        cy.then(() => dragMarker(issueId, 'top', 18, 12, false, true));
        cy.then(() => cy.request(`/api/issues/${issueId}`).then(({ body }) => {
            expect(body.position).to.deep.equal(position);
        }));

        cy.changeWorkspace('Review');
        cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-top`).should('have.class', 'cvat-issue-label-draggable')
            .click());
        getResizeHandles('top');
        cy.request(`/api/jobs/${jobId}/annotations`).then(({ body }) => expect(body).to.deep.equal(annotations));
        cy.get('.cvat-issue-dialog-remove-button').click();
        cy.get('.cvat-modal-confirm-remove-issue').contains('button', 'Delete').click();
        cy.get('.cvat-modal-confirm-remove-issue').should('not.exist');
    });

    it('undoes and redoes saved issue moves and resizes, including after a rejected undo', () => {
        const positions = [[0.5, 0.5, 0.5, 0, 0, 0, 0.3, 0.3, 0.3, 0, 0, 0, 0, 0, 0, 0]];
        const perspective = {
            format: '3d-perspective-v1', position: [4, 3, 2], target: [0.5, 0.5, 0.5], up: [0, 0, 1], zoom: 1,
        };
        let issueId;
        let cameraBeforeReplay;
        cy.getCookie('csrftoken').then((cookie) => cy.request({
            method: 'POST',
            url: '/api/issues',
            headers: { 'X-CSRFToken': cookie.value },
            body: {
                job: jobId,
                frame: 0,
                position: positions[0],
                metadata: { views: { perspective } },
                message: 'Track issue geometry edits',
            },
        })).then(({ body }) => { issueId = body.id; });

        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=0`);
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.then(() => cy.intercept('PATCH', `/api/issues/${issueId}`).as('issuePosition'));
        cy.then(() => dragMarker(issueId, 'top', 18, 12, false, true));
        cy.wait('@issuePosition').then(({ response }) => {
            expect(response.statusCode).to.equal(200);
            expect(response.body.position.slice(0, 3)).not.to.deep.equal(positions[0].slice(0, 3));
            positions.push(response.body.position);
        });
        resizeIssueRegion('top', 12, 10);
        cy.wait('@issuePosition').then(({ response }) => {
            expect(response.statusCode).to.equal(200);
            expect(response.body.position.slice(6, 9)).not.to.deep.equal(positions[1].slice(6, 9));
            positions.push(response.body.position);
        });

        cy.changeWorkspace('Standard 3D');
        cy.get('.cvat-annotation-header-undo-button').should('have.css', 'pointer-events', 'none');
        cy.changeWorkspace('Review');

        cy.then(() => cy.intercept({ method: 'PATCH', url: `/api/issues/${issueId}`, times: 1 }, {
            statusCode: 403, body: { detail: 'Rejected undo' },
        }).as('rejectedUndo'));
        cy.get('.cvat-annotation-header-undo-button').click();
        cy.wait('@rejectedUndo');
        cy.contains('Could not undo').should('be.visible');

        function replay(direction, index) {
            cy.get(`.cvat-annotation-header-${direction}-button`).click();
            cy.wait('@issuePosition').then(({ response }) => {
                expect(response.statusCode).to.equal(200);
                expect(response.body.position).to.deep.equal(positions[index]);
                expect(response.body.metadata.views.perspective).to.deep.equal(perspective);
            });
            cy.get('.cvat-canvas3d-perspective canvas').should(([canvas]) => {
                const cuboid = canvas.scene.getObjectByName(`cvat-issue-cuboid-${issueId}`);
                expect(cuboid.position.toArray()).to.deep.equal(positions[index].slice(0, 3));
                expect(cuboid.scale.toArray()).to.deep.equal(positions[index].slice(6, 9));
            });
        }

        cy.get('.cvat-player-next-button').click();
        cy.checkFrameNum(1);
        replay('undo', 1);
        cy.checkFrameNum(0);
        orthographicCameraPose('top').then((pose) => { cameraBeforeReplay = pose; });
        replay('undo', 0);
        orthographicCameraPose('top').then((pose) => expect(pose).to.deep.equal(cameraBeforeReplay));
        replay('redo', 1);
        replay('redo', 2);
        orthographicCameraPose('top').then((pose) => expect(pose).to.deep.equal(cameraBeforeReplay));

        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-dialog-remove-button').click();
        cy.get('.cvat-modal-confirm-remove-issue').contains('button', 'Delete').click();
        cy.get('.cvat-annotation-header-undo-button').should('have.css', 'pointer-events', 'none');
    });

    it('moves the selected cuboid when issue regions overlap', () => {
        const position = [0, 0, 1, 0, 0, 0, 3, 3, 2, 0, 0, 0, 0, 0, 0, 0];
        const ids = [];
        cy.getCookie('csrftoken').then((cookie) => {
            ['First snapshot', 'Second snapshot'].forEach((message) => cy.request({
                method: 'POST',
                url: '/api/issues',
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    job: jobId, frame: 0, position, message,
                },
            }).then(({ body }) => { ids.push(body.id); }));
        });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=0`);
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${ids[0]}`).click());
        cy.get('.cvat-issue-dialog').should('contain.text', 'First snapshot');
        cy.intercept('PATCH', '/api/issues/*').as('moveOverlappingIssue');
        cy.get('.cvat-canvas3d-topview canvas').then(($canvas) => issueCuboidBodyPoint($canvas[0], ids[0]))
            .then(({ canvas, clientX, clientY }) => {
                const pointer = {
                    eventConstructor: 'PointerEvent', pointerId: 1, button: 0, isPrimary: true,
                };
                cy.wrap(canvas).trigger('pointerdown', { ...pointer, clientX, clientY });
                cy.get('body').trigger('pointermove', {
                    ...pointer, clientX: clientX + 18, clientY: clientY + 12,
                });
                cy.get('body').trigger('pointerup', pointer);
            });
        cy.wait('@moveOverlappingIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(200);
            expect(response.body.id).to.equal(ids[0]);
            expect(response.body.position).not.to.deep.equal(position);
        });
        cy.then(() => cy.request(`/api/issues/${ids[1]}`).then(({ body }) => {
            expect(body.position).to.deep.equal(position);
        }));
        cy.getCookie('csrftoken').then((cookie) => ids.forEach((id) => cy.request({
            method: 'DELETE', url: `/api/issues/${id}`, headers: { 'X-CSRFToken': cookie.value },
        })));
    });

    it('opens a sidebar issue when the Perspective anchor is off-screen', () => {
        let issueId;
        cy.getCookie('csrftoken').then((cookie) => cy.request({
            method: 'POST',
            url: '/api/issues',
            headers: { 'X-CSRFToken': cookie.value },
            body: {
                job: jobId, frame: 0, position: [0.5, 0.5, 0.5], message: 'Review an off-screen location',
            },
        }).then(({ body }) => { issueId = body.id; }));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=0`);
        cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-perspective`).should('be.visible'));
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => afterRender($canvas[0], (camera) => {
            camera.setViewOffset(100, 100, 200, 0, 100, 100);
        }));
        cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-perspective`).should('not.exist'));
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-dialog').should('be.visible').and('contain.text', 'Review an off-screen location');
        cy.getCookie('csrftoken').then((cookie) => cy.request({
            method: 'DELETE', url: `/api/issues/${issueId}`, headers: { 'X-CSRFToken': cookie.value },
        }));
    });

    it('creates an independent Perspective point on the first single click and persists it', () => {
        let issueId;
        let position;
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        activatePointIssueTool();
        placeCloudIssuePoint('perspective');
        checkSimpleIssueForm();
        cy.get('#issue_description').type('Review this Perspective cloud point');
        cy.intercept('POST', '/api/issues**').as('perspectiveCloudIssue');
        cy.get('.cvat-create-issue-dialog-submit-button').click();
        cy.wait('@perspectiveCloudIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            issueId = response.body.id;
            position = response.body.position;
            expect(position).to.have.length(3);
            expect(response.body.frame).to.equal(0);
            expect(response.body.metadata).to.equal(null);
        });
        cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            const cloud = $canvas[0].scene.children.find((child) => child.isPoints);
            const vertices = cloud.geometry.attributes.position;
            const vector = cloud.position.clone();
            let found = false;
            for (let index = 0; index < vertices.count && !found; index++) {
                vector.fromBufferAttribute(vertices, index).applyMatrix4(cloud.matrixWorld);
                found = Math.abs(vector.x - position[0]) < 1e-6 &&
                    Math.abs(vector.y - position[1]) < 1e-6 && Math.abs(vector.z - position[2]) < 1e-6;
            }
            expect(found, 'issue is anchored to an actual cloud sample').to.equal(true);
        });
        cy.reload();
        cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-perspective`)
            .should('contain.text', 'Review this Perspective cloud point'));
        cy.getCookie('csrftoken').then((cookie) => cy.request({
            method: 'DELETE', url: `/api/issues/${issueId}`, headers: { 'X-CSRFToken': cookie.value },
        }));
    });

    it('keeps a newer draft when a previous frame’s issue finishes saving', () => {
        let releaseResponse;
        cy.intercept('POST', '/api/issues**', (request) => request.continue(() => (
            new Cypress.Promise((resolve) => { releaseResponse = resolve; })
        ))).as('pendingIssue');
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=0`);
        activatePointIssueTool();
        placeCloudIssuePoint('perspective');
        cy.get('#issue_description').type('Issue on the previous frame');
        cy.get('.cvat-create-issue-dialog-submit-button').click();
        cy.wrap(null).should(() => expect(releaseResponse).to.be.a('function'));

        cy.get('.cvat-player-next-button').click();
        cy.checkFrameNum(1);
        activatePointIssueTool();
        placeCloudIssuePoint('perspective');
        cy.get('#issue_description').type('Second draft');
        cy.then(() => releaseResponse());
        cy.wait('@pendingIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            cy.getCookie('csrftoken').then((cookie) => cy.request({
                method: 'DELETE', url: `/api/issues/${response.body.id}`, headers: { 'X-CSRFToken': cookie.value },
            }));
        });
        cy.get('#issue_description').should('have.value', 'Second draft');
        cy.get('.cvat-create-issue-dialog-cancel-button').click();
    });

    it('shows review labels and point markers while retaining keyboard access', () => {
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        const description = 'Review this point anchor';
        createIssue(description).then((id) => {
            const marker = `.cvat-canvas3d-issue-region[data-issue-id="${id}"]`;
            ['perspective', 'top', 'side', 'front'].forEach((view) => {
                cy.get(`${marker}[data-view="${view}"]`).should('be.visible').and(([dot]) => {
                    expect(dot.ownerDocument.defaultView.getComputedStyle(dot, '::after').backgroundColor)
                        .not.to.equal('rgba(0, 0, 0, 0)');
                });
                cy.get(`#cvat-hidden-issue-label-${id}-${view}`).should('be.visible').and(([label]) => {
                    expect(label.textContent).to.contain(description);
                    expect(label.ownerDocument.defaultView.getComputedStyle(label).color)
                        .not.to.equal('rgba(0, 0, 0, 0)');
                });
            });
            cy.get(`#cvat-hidden-issue-label-${id}-top`).focus();
            cy.get(`#cvat-hidden-issue-label-${id}-top`).type('{enter}');
            cy.get('.cvat-issue-dialog').should('contain.text', description);
            cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
            cy.contains('[role="tab"]', 'Issues').click();
            cy.get('.cvat-issues-sidebar-shown-issues').click();
            cy.get(marker).should('not.exist');
            cy.get(`#cvat-hidden-issue-label-${id}-perspective`).should('not.exist');
            cy.get('.cvat-issues-sidebar-hidden-issues').click();
            cy.get(`#cvat-hidden-issue-label-${id}-perspective`).should('be.visible');
        });
    });

    it('projects point and cuboid issues onto calibrated related images without labels', () => {
        const issueIds = [];
        // The test camera translates LiDAR coordinates by [0.2, 0, 1.7].
        const positions = [
            [-0.2, 0, 8.3],
            [1.8, 0, 8.3, 0, 0, 0, 2, 2, 2, 0, 0, 0, 0, 0, 0, 0],
        ];
        seedCuboid(positions[1]);
        cy.getCookie('csrftoken').then((cookie) => {
            positions.forEach((position) => cy.request({
                method: 'POST',
                url: '/api/issues',
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    job: jobId, frame: 0, position, message: 'Camera projection issue',
                },
            }).then(({ body }) => { issueIds.push(body.id); }));
        });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.then(() => {
            cy.get(`.cvat-context-image-issue-point[data-issue-id="${issueIds[0]}"]`).first().should(($marker) => {
                expect(Number($marker.attr('cx'))).to.be.closeTo(609.6, 0.1);
                expect(Number($marker.attr('cy'))).to.be.closeTo(172.9, 0.1);
            });
            cy.get(`.cvat-context-image-issue-cuboid[data-issue-id="${issueIds[1]}"]`).first()
                .find('polygon').should('have.length', 6);
        });
        cy.get('.cvat-context-image-issue-projection')
            .should(($projections) => {
                $projections.find('circle, polygon, line').each((_, projection) => {
                    expect(projection.ownerDocument.defaultView.getComputedStyle(projection).pointerEvents)
                        .to.equal('none');
                });
            }).find('text').should('not.exist');

        cy.then(() => {
            const projection = `.cvat-context-image-issue-cuboid[data-issue-id="${issueIds[1]}"]`;
            const expanded = '.cvat-canvas-grid-fullscreen-item';
            cy.get(projection).first().closest('.cvat-canvas-grid-item')
                .find('.cvat-grid-item-fullscreen-handler').click();
            const annotation = '.cvat-objects-sidebar-state-item';
            const face = `${expanded} .cvat-context-image-cuboid-projection polygon`;
            cy.get(face).last().trigger('mouseover');
            cy.get(annotation).should('have.class', 'cvat-objects-sidebar-state-active-item');
            cy.get(face).last().click();
            cy.get(annotation).should('have.class', 'cvat-objects-sidebar-state-active-item');
            cy.get(expanded).should('exist');
            cy.get(face).last().dblclick();
            cy.get(expanded).should('not.exist');
            cy.get(projection).should('exist');
            checkIssueCuboidFit(issueIds[1]);
        });

        function checkCuboidColor(color, hex) {
            cy.then(() => {
                cy.get(`.cvat-context-image-issue-cuboid[data-issue-id="${issueIds[1]}"]`).first()
                    .should(($projection) => {
                        const pattern = $projection.find('pattern');
                        expect($projection.find('g[fill]')).to.have.attr('fill', `url(#${pattern.attr('id')})`);
                        expect(pattern.find('rect')).to.have.attr('fill', color);
                        expect($projection.find('g[stroke]')).to.have.attr('stroke', color);
                    });
            });
            ['perspective', 'topview', 'sideview', 'frontview'].forEach((view) => {
                cy.get(`.cvat-canvas3d-${view} canvas`).should(([canvas]) => {
                    const cuboid = canvas.scene.getObjectByName(`cvat-issue-cuboid-${issueIds[1]}`);
                    expect(cuboid.material.color.getHexString(), view).to.equal(hex);
                });
            });
        }

        checkCuboidColor('red', 'ff0000');
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueIds[1]}`).trigger('mouseover'));
        checkCuboidColor('yellow', 'ffff00');
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueIds[1]}`).trigger('mouseout'));
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueIds[1]}`).trigger('click'));
        cy.get('.cvat-issue-dialog').should('be.visible');
        checkCuboidColor('red', 'ff0000');
        cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
        checkCuboidColor('red', 'ff0000');

        cy.getCookie('csrftoken').then((cookie) => {
            issueIds.forEach((id) => cy.request({
                method: 'DELETE', url: `/api/issues/${id}`, headers: { 'X-CSRFToken': cookie.value },
            }));
        });
    });

    it('focuses an issue from a docked image and restores the grid when focusing an expanded annotation', () => {
        let issueId;
        const cuboid = [1.8, 0, 8.3, 0, 0, 0, 2, 2, 2, 0, 0, 0, 0, 0, 0, 0];
        seedCuboid([-3.8, ...cuboid.slice(1)]);
        cy.getCookie('csrftoken').then((cookie) => cy.request({
            method: 'POST',
            url: '/api/issues',
            headers: { 'X-CSRFToken': cookie.value },
            body: {
                job: jobId, frame: 0, position: cuboid, message: 'Focus this cuboid issue',
            },
        })).then(({ body }) => { issueId = body.id; });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);

        const expanded = '.cvat-canvas-grid-fullscreen-item';
        cy.then(() => {
            const projection = `.cvat-context-image-issue-cuboid[data-issue-id="${issueId}"]`;
            cy.get(projection).first().find('polygon').last().then(([face]) => {
                const vertices = Array.from(face.points);
                const [x, y] = vertices.reduce(([sx, sy], vertex) => [sx + vertex.x, sy + vertex.y], [0, 0]);
                const point = new face.ownerDocument.defaultView.DOMPoint(x / vertices.length, y / vertices.length)
                    .matrixTransform(face.getScreenCTM());
                const target = face.ownerDocument.elementFromPoint(point.x, point.y);
                expect(target?.classList.contains('cvat-context-image-svg-overlay-hit-area')).to.equal(true);
                const bounds = target.getBoundingClientRect();
                cy.wrap(target).dblclick(point.x - bounds.left, point.y - bounds.top, { scrollBehavior: false });
            });
            cy.get(expanded).should('not.exist');
            checkIssueCuboidFit(issueId);
            cy.get(projection).first().closest('.cvat-canvas-grid-item')
                .find('.cvat-grid-item-fullscreen-handler').click();
        });
        cy.get(`${expanded} .cvat-context-image-cuboid-projection polygon`).last().dblclick();
        cy.get(expanded).should('not.exist');
        cy.get('.cvat-context-image-cuboid-projection').should('exist');
    });

    it('reveals Perspective when focusing a cuboid from the Objects sidebar', () => {
        let shapeId;
        seedCuboid([0.8, 0.2, 0.5, 0, 0, 0, 0.5, 0.5, 0.5, 0, 0, 0, 0, 0, 0, 0]).then((id) => {
            shapeId = id;
        });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);

        const perspective = '.cvat-canvas3d-perspective';
        const expanded = '.cvat-canvas-grid-fullscreen-item';
        const object = '.cvat-objects-sidebar-state-item';
        const expandView = (selector) => {
            cy.get(selector).first().closest('.cvat-canvas-grid-item')
                .find('.cvat-grid-item-fullscreen-handler').click();
            cy.get(expanded).find(selector).should('exist');
        };

        ['.cvat-context-image-wrapper', '.cvat-canvas3d-topview'].forEach((view) => {
            expandView(view);
            cy.get(object).should('have.length', 1).dblclick();
            cy.get(expanded).should('not.exist');
        });
        cy.get(`${perspective} canvas`).then(([canvas]) => settledPerspectiveSnapshot(canvas, shapeId)
            .then(({ point }) => {
                const bounds = canvas.getBoundingClientRect();
                expect(point.clientX).to.be.closeTo(bounds.left + bounds.width / 2, 1);
                expect(point.clientY).to.be.closeTo(bounds.top + bounds.height / 2, 1);
            }));

        expandView(perspective);
        cy.get(object).dblclick();
        cy.get(expanded).find(perspective).should('exist');
    });

    it('clips issue labels to the visible cuboid region in orthographic views', () => {
        const fixtureId = 2147483000;
        const ids = [];
        let labelId;
        cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => { labelId = body.results[0].id; });
        [0.9, 0.1, 0.78].forEach((depth) => {
            cy.getCookie('csrftoken').then((cookie) => cy.request({
                method: 'POST',
                url: '/api/issues',
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    job: jobId,
                    frame: 0,
                    position: [0.5, depth, 0.5, 0, 0, 0, 0.2, 0.2, 0.2, 0, 0, 0, 0, 0, 0, 0],
                    message: `Review region at depth ${depth}`,
                },
            }).then(({ body }) => { ids.push(body.id); }));
        });
        // Isolate the focused annotation in the browser without editing the task's annotations.
        cy.intercept('GET', `/api/jobs/${jobId}/annotations*`, (request) => request.continue((response) => {
            const { body } = response;
            body.shapes = [{
                id: fixtureId,
                frame: 0,
                label_id: labelId,
                type: 'cuboid',
                points: [0.5, 0.5, 0.5, 0, 0, 0, 0.3, 0.3, 0.3, 0, 0, 0, 0, 0, 0, 0],
                attributes: [],
                occluded: false,
                z_order: 0,
                rotation: 0,
                group: 0,
                source: 'manual',
                elements: [],
            }];
            body.tracks = [];
            body.tags = [];
        }));
        cy.intercept({ method: 'GET', pathname: '/api/issues' }, (request) => request.continue((response) => {
            const { body } = response;
            body.results = body.results.filter((issue) => ids.includes(issue.id));
            body.count = body.results.length;
        }));
        cy.intercept({ method: 'GET', pathname: '/api/comments' }, (request) => request.continue((response) => {
            const { body } = response;
            body.results = body.results.filter((comment) => ids.includes(comment.issue));
            body.count = body.results.length;
        }));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.contains('[role="tab"]', 'Objects').click();
        cy.get('.cvat-objects-sidebar-state-item').first().trigger('mouseover');
        cy.get('.cvat-canvas3d-sideview canvas').should(($canvas) => {
            const object = $canvas[0].getDrawnObjects().find(({ state }) => state.serverID === fixtureId);
            expect(object.cuboid.side.visible, 'annotation depth slice is active').to.equal(true);
        });
        cy.then(() => {
            ids.slice(0, 2).forEach((id) => {
                cy.get(`#cvat-hidden-issue-label-${id}-side`).should('not.exist');
                cy.get(`#cvat-hidden-issue-label-${id}-perspective`).should('be.visible');
            });
            // Its center is outside the slice, but part of its volume is still visible.
            cy.get(`#cvat-hidden-issue-label-${ids[2]}-side`).should('be.visible');
            cy.get(`#cvat-hidden-issue-label-${ids[0]}-perspective`).click();
            cy.get(`#cvat-hidden-issue-label-${ids[0]}-side`).should('be.visible');
        });
        ['top', 'side', 'front'].forEach(getResizeHandles);
        cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
        cy.getCookie('csrftoken').then((cookie) => ids.forEach((id) => cy.request({
            method: 'DELETE', url: `/api/issues/${id}`, headers: { 'X-CSRFToken': cookie.value },
        })));
    });

    it('snapshots the cuboid geometry for both context menu issue actions', () => {
        const points = [0.5, 0.5, 0.5, 0.16, -0.24, 0.25, 0.3, 0.3, 0.3, 0, 0, 0, 0, 0, 0, 0];
        seedCuboid(points);
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.get('.cvat-canvas3d-perspective').should('be.visible');
        cy.get('.cvat-canvas3d-perspective .cvat-spinner-container').should('not.exist');
        cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
        cy.get('#cvat-objects-sidebar-state-item-1').should('have.class', 'cvat-objects-sidebar-state-active-item');
        rightClickCuboid();
        cy.intercept('POST', '/api/issues**').as('cuboidIssue');
        cy.contains('.cvat-context-menu-item', 'Quick issue: incorrect position').click();
        cy.wait('@cuboidIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            expect(response.body.position).to.deep.equal(points);
            expect(response.body.metadata).to.equal(null);
            cy.get(`#cvat-hidden-issue-label-${response.body.id}-perspective`).click();
        });
        cy.get('.cvat-issue-dialog').should('be.visible');
        cy.get('.cvat-objects-sidebar-state-active-item').should('not.exist');
        ['top', 'side', 'front'].forEach((view) => {
            cy.get(`.cvat-canvas3d-${view}view canvas`).should(($canvas) => {
                const { cuboid } = $canvas[0].getDrawnObjects().find(({ state }) => state.clientID === 1);
                expect(cuboid[view].visible, `annotation visible in ${view}`).to.equal(true);
                expect(cuboid[view].getObjectByName('edges')).to.exist;
            });
        });
        cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
        cy.get('.cvat-issue-dialog').should('not.exist');
        cy.get('.cvat-canvas3d-perspective canvas').click(50, 50);
        cy.get('.cvat-objects-sidebar-state-active-item').should('not.exist');
        cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            const { cuboid } = $canvas[0].getDrawnObjects().find(({ state }) => state.clientID === 1);
            ['top', 'side', 'front'].forEach((view) => expect(cuboid[view].visible).to.equal(false));
        });
        cy.get('#cvat-objects-sidebar-state-item-1').find('.cvat-object-item-button-lock-enabled').click();
        cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
        cy.get('.cvat-canvas3d-topview canvas').should(($canvas) => {
            const { state, cuboid } = $canvas[0].getDrawnObjects().find((object) => object.state.clientID === 1);
            expect(state.lock).to.equal(false);
            expect(cuboid.top.visible).to.equal(true);
            expect($canvas[0].scene.getObjectByName('2DResizeHelper_0')).not.to.exist;
        });
        rightClickCuboid();
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        cy.get('.cvat-create-issue-dialog').should('be.visible');
        cy.get('.cvat-issue-dialog').should('not.exist');
        cy.get('.cvat-canvas3d-topview canvas').should(($canvas) => {
            const { scene } = $canvas[0];
            const draft = scene.getObjectByName('cvat-issue-cuboid-0');
            expect(draft.position.toArray()).to.deep.equal(points.slice(0, 3));
            expect(draft.scale.toArray()).to.deep.equal(points.slice(6, 9));
            expect(scene.getObjectByName('2DResizeHelper_0')).to.exist;
        });
        resizeIssueRegion('top', 12, 10);
        cy.get('.cvat-create-issue-dialog').within(() => {
            cy.get('#issue_description').type('Check the cuboid extents');
            cy.contains('button', 'Submit').click();
        });
        cy.wait('@cuboidIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            expect(response.body.position.slice(3, 6)).to.deep.equal(points.slice(3, 6));
            expect(response.body.position.slice(6, 9)).not.to.deep.equal(points.slice(6, 9));
            cy.get('.cvat-canvas3d-topview canvas').should(($canvas) => {
                const { state } = $canvas[0].getDrawnObjects().find((object) => object.state.clientID === 1);
                expect(state.points).to.deep.equal(points);
            });
            cy.removeIssue(`#cvat-hidden-issue-label-${response.body.id}-perspective`);
            cy.get(`#cvat-hidden-issue-label-${response.body.id}-perspective`).should('not.exist');
        });
        cy.get('#cvat-objects-sidebar-state-item-1').find('.cvat-object-item-menu-button').click();
        cy.get('.cvat-object-item-menu:visible').should('be.visible').and('not.contain.text', 'Remove');
        cy.get('#cvat-objects-sidebar-state-item-1').find('.cvat-object-item-menu-button').click();
        cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
        cy.get('#cvat-objects-sidebar-state-item-1').should('have.class', 'cvat-objects-sidebar-state-active-item');
        cy.get('body').type('{del}');
        cy.get('body').type('{shift}{del}');
        cy.get('.cvat-modal-confirm-remove-object').should('not.exist');
        cy.get('#cvat-objects-sidebar-state-item-1').should('be.visible');

        cy.changeWorkspace('Standard 3D');
        cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
        getResizeHandles('top').then(([canvas]) => (
            resizeHandlePoint(canvas).then((from) => ({ canvas, from }))
        )).then(({ canvas, from }) => {
            const mouse = { eventConstructor: 'MouseEvent', button: 0, detail: 1 };
            const to = { clientX: from.clientX + 12, clientY: from.clientY + 10 };
            cy.wrap(canvas).trigger('mousedown', { ...mouse, ...from, buttons: 1 });
            cy.then(() => afterRender(canvas, () => undefined));
            cy.wrap(canvas).trigger('mousemove', { ...mouse, ...to, buttons: 1 });
            cy.then(() => afterRender(canvas, () => undefined));
            cy.wrap(canvas).trigger('mouseup', { ...mouse, ...to });
        });
        cy.get('.cvat-canvas3d-topview canvas').should(([canvas]) => {
            const { state } = canvas.getDrawnObjects()[0];
            expect(state.points.slice(3, 6)).to.deep.equal(points.slice(3, 6));
            expect(state.points.slice(6, 8)).not.to.deep.equal(points.slice(6, 8));
            expect(state.points[8], 'hidden dimension').to.equal(points[8]);
        });
        cy.get('#cvat-objects-sidebar-state-item-1').find('.cvat-object-item-menu-button').click();
        cy.contains('.cvat-object-item-menu:visible button', 'Remove').should('be.visible');
        cy.get('#cvat-objects-sidebar-state-item-1').find('.cvat-object-item-menu-button').click();

        // Discard the unsaved resize before the next test navigates away.
        cy.get('.cvat-annotation-header-undo-button').click();
        cy.get('.cvat-canvas3d-topview canvas').should(([canvas]) => {
            expect(canvas.getDrawnObjects()[0].state.points).to.deep.equal(points);
        });
    });

    it('keeps review points and labels below context menus, discussions and modal windows', () => {
        const issueIds = [];
        seedCuboid([0, 0, 1, 0, 0, 0.25, 1.5, 1, 2, 0, 0, 0, 0, 0, 0, 0]);
        const checkCover = (cover, target) => {
            const bounds = cover.getBoundingClientRect();
            const rect = target.getBoundingClientRect();
            const left = Math.max(bounds.left, rect.left);
            const top = Math.max(bounds.top, rect.top);
            const right = Math.min(bounds.right, rect.right);
            const bottom = Math.min(bounds.bottom, rect.bottom);
            expect(right - left, 'test elements overlap horizontally').to.be.greaterThan(0);
            expect(bottom - top, 'test elements overlap vertically').to.be.greaterThan(0);
            const element = cover.ownerDocument.elementFromPoint((left + right) / 2, (top + bottom) / 2);
            expect(cover.contains(element), 'window receives input above the review overlay').to.equal(true);
        };

        cy.getCookie('csrftoken').then((cookie) => {
            ['First overlapping review issue', 'Second overlapping review issue'].forEach((message) => {
                cy.request({
                    method: 'POST',
                    url: '/api/issues',
                    headers: { 'X-CSRFToken': cookie.value },
                    body: {
                        job: jobId, frame: 0, position: [0, 0, 1], message,
                    },
                }).then(({ body }) => { issueIds.push(body.id); });
            });
        });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.then(() => cy.get(`.cvat-canvas3d-issue-region[data-issue-id="${issueIds[1]}"][data-view="perspective"]`)
            .then(($marker) => {
                const rect = $marker[0].getBoundingClientRect();
                cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
                cy.get('#cvat-objects-sidebar-state-item-1')
                    .should('have.class', 'cvat-objects-sidebar-state-active-item');
                cy.get('.cvat-canvas3d-perspective canvas').trigger('contextmenu', {
                    button: 2, clientX: rect.left + rect.width / 2 - 12, clientY: rect.top + rect.height / 2 - 12,
                });
                cy.get('.cvat-canvas-context-menu').should('be.visible').should(($menu) => {
                    checkCover($menu[0], $marker[0]);
                    checkCover($menu[0], $menu[0].ownerDocument
                        .getElementById(`cvat-hidden-issue-label-${issueIds[1]}-perspective`));
                });
            }));
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        cy.get('.cvat-create-issue-dialog').should('be.visible').should(($dialog) => {
            checkCover($dialog[0], $dialog[0].ownerDocument
                .getElementById(`cvat-hidden-issue-label-${issueIds[1]}-perspective`));
        });
        cy.get('.cvat-create-issue-dialog-cancel-button').click();

        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueIds[0]}`).click());
        cy.get('.cvat-issue-dialog').should('be.visible').should(($dialog) => {
            checkCover($dialog[0], $dialog[0].ownerDocument
                .getElementById(`cvat-hidden-issue-label-${issueIds[1]}-perspective`));
        });
        cy.get('.cvat-issue-restore-view').should('not.exist');
        cy.openSettings();
        cy.get('.ant-modal-wrap').filter(':visible').should(($modal) => {
            $modal[0].ownerDocument.querySelectorAll('.cvat-canvas3d-issue-region, .cvat-hidden-issue-label')
                .forEach((target) => { checkCover($modal[0], target); });
        });
        cy.closeSettings();
        cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
    });

    it('drags draft and saved markers in orthographic planes and restores canceled or failed moves', () => {
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=1`);
        cy.checkFrameNum(1);
        cy.get('.cvat-issue-control').should('not.have.class', 'cvat-disabled-canvas-control').click();
        placeCloudIssuePoint();
        cy.get('#issue_description').type('Move this review point');
        let draftRect;
        const draftSelector = '.cvat-canvas3d-issue-region[data-issue-id="0"][data-view="top"]';
        cy.get(draftSelector).then(($marker) => { draftRect = $marker[0].getBoundingClientRect(); });
        dragMarker(0, 'top', 16, -10);
        cy.get(draftSelector).should(($marker) => {
            const rect = $marker[0].getBoundingClientRect();
            expect(rect.left - draftRect.left).to.be.closeTo(16, 1);
            expect(rect.top - draftRect.top).to.be.closeTo(-10, 1);
        });
        cy.get('#issue_description').should('have.value', 'Move this review point');
        cy.intercept('POST', '/api/issues**').as('createDraggableIssue');
        cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
        cy.wait('@createDraggableIssue').then(({ response }) => {
            const { id } = response.body;
            let { position } = response.body;
            const focusIssue = () => {
                cy.contains('[role="tab"]', 'Issues').click();
                cy.get(`#cvat-objects-sidebar-issue-item-${id}`).click();
                cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
            };
            [['top', 2], ['side', 1], ['front', 0]].forEach(([view, depthAxis]) => {
                cy.then(() => {
                    focusIssue();
                    const before = [...position];
                    cy.intercept('PATCH', `/api/issues/${id}`).as(`moveReviewIssue-${view}`);
                    dragMarker(id, view, 12, -8, false, view === 'side');
                    cy.wait(`@moveReviewIssue-${view}`).then(({ response: moved }) => {
                        expect(moved.statusCode).to.equal(200);
                        expect(moved.body.position[depthAxis]).to.be.closeTo(before[depthAxis], 0.000001);
                        expect(moved.body.position).not.to.deep.equal(before);
                        expect(moved.body.resolved).to.equal(false);
                        position = moved.body.position;
                    });
                    cy.get('.cvat-issue-dialog').should('not.exist');
                });
            });
            cy.reload();
            cy.goCheckFrameNumber(1);
            focusIssue();
            cy.get(`#cvat-hidden-issue-label-${id}-perspective`).should('contain.text', 'Move this review point');
            cy.request(`/api/issues/${id}`).then(({ body }) => expect(body.position).to.deep.equal(position));
            dragMarker(id, 'top', 24, 12, true);
            cy.request(`/api/issues/${id}`).then(({ body }) => expect(body.position).to.deep.equal(position));
            focusIssue();
            cy.intercept({ method: 'PATCH', url: `/api/issues/${id}`, times: 1 }, {
                statusCode: 403, body: { detail: 'Test rejected move' },
            }).as('rejectedMove');
            const selector = `.cvat-canvas3d-issue-region[data-issue-id="${id}"][data-view="front"]`;
            let beforeRect;
            cy.get(selector).then(($marker) => { beforeRect = $marker[0].getBoundingClientRect(); });
            dragMarker(id, 'front', 24, 12);
            cy.wait('@rejectedMove');
            cy.contains('Could not move the issue').should('be.visible');
            cy.get(selector).should(($marker) => {
                const rect = $marker[0].getBoundingClientRect();
                expect(rect.left).to.be.closeTo(beforeRect.left, 1);
                expect(rect.top).to.be.closeTo(beforeRect.top, 1);
            });
            cy.request(`/api/issues/${id}`).then(({ body }) => expect(body.position).to.deep.equal(position));
            cy.goCheckFrameNumber(0);
            cy.checkFrameNum(0);
        });
    });

    it('snapshots the current track frame and keeps the region after annotation deletion', () => {
        let trackId;
        let issueId;
        let savedPosition;
        const points = [0, 0, 1, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0];
        cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => cy.getCookie('csrftoken').then((cookie) => {
            cy.request({
                method: 'PATCH',
                url: `/api/jobs/${jobId}/annotations?action=create`,
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    shapes: [],
                    tags: [],
                    tracks: [{
                        frame: 0,
                        label_id: body.results[0].id,
                        attributes: [],
                        shapes: [0, 2].map((frame) => ({
                            frame,
                            type: 'cuboid',
                            points: [frame, ...points.slice(1)],
                            attributes: [],
                            occluded: false,
                            outside: false,
                            z_order: 0,
                            rotation: 0,
                        })),
                    }],
                },
            }).then(({ body: annotations }) => { trackId = annotations.tracks[0].id; });
        }));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=1`);
        cy.get('.cvat-context-image-canvas').first().should('be.visible');
        cy.then(() => rightClickCuboid(trackId));
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        checkSimpleIssueForm();
        cy.get('#issue_description').type('Check this track on the current frame');
        cy.intercept('POST', '/api/issues**').as('trackFrameIssue');
        cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
        cy.wait('@trackFrameIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            expect(response.body.position).to.deep.equal([1, ...points.slice(1)]);
            expect(response.body.frame).to.equal(1);
            issueId = response.body.id;
        });
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`)
            .should('contain.text', 'Check this track on the current frame')
            .and('not.contain.text', 'Frame 1')
            .and('not.contain.text', 'Track #'));
        [0, 2].forEach((frame) => {
            cy.goCheckFrameNumber(frame);
            cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).should('not.exist'));
            cy.then(() => cy.get(`#cvat-hidden-issue-label-${issueId}-perspective`).should('not.exist'));
        });
        cy.get('.cvat-issues-sidebar-previous-frame').click();
        cy.checkFrameNum(1);
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        getResizeHandles('top');
        cy.then(() => {
            cy.intercept('PATCH', `/api/issues/${issueId}`).as('moveTrackFrameIssue');
            dragMarker(issueId, 'top', 10, -6, false, true);
            cy.wait('@moveTrackFrameIssue').then(({ response }) => {
                savedPosition = response.body.position;
            });
        });
        cy.reload();
        cy.goCheckFrameNumber(1);
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-dialog').should('not.contain.text', 'Frame 1').and('not.contain.text', 'Track #');
        cy.get('.cvat-issue-dialog input').type('The position needs correction');
        cy.get('.cvat-issue-dialog').contains('button', 'Comment').click();
        cy.get('.cvat-issue-dialog').contains('The position needs correction').should('be.visible');
        cy.get('.cvat-issue-dialog').contains('button', 'Resolve').click();

        // Removing the source annotation leaves the issue's own cuboid intact.
        cy.getCookie('csrftoken').then((cookie) => cy.request({
            method: 'DELETE',
            url: `/api/jobs/${jobId}/annotations`,
            headers: { 'X-CSRFToken': cookie.value },
        }));
        cy.reload();
        cy.goCheckFrameNumber(1);
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-dialog').should('be.visible').and('contain.text', 'The position needs correction');
        cy.get('.cvat-issue-dialog').contains('button', 'Reopen').click();
        cy.get('.cvat-issue-dialog').contains('button', 'Resolve').should('be.visible');
        cy.then(() => cy.request(`/api/issues/${issueId}`).then(({ body }) => {
            expect(body.position).to.deep.equal(savedPosition);
            expect(body.resolved).to.equal(false);
        }));
    });

    it('snapshots an unsaved cuboid without saving the annotation', () => {
        cy.visit(`/tasks/${taskId}/jobs/${jobId}`);
        cy.changeWorkspace('Standard 3D');
        cy.create3DCuboid({
            x: 400, y: 250, labelName: 'car', objectType: 'Shape',
        });
        cy.changeWorkspace('Review');
        cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID SHAPE').trigger('mouseover');
        rightClickCuboid();
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        checkSimpleIssueForm();
        cy.get('#issue_description').type('Review this newly created cuboid');
        cy.intercept('POST', '/api/issues**').as('newCuboidIssue');
        cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
        cy.wait('@newCuboidIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            expect(response.body.position).to.have.length(16);
            cy.request(`/api/jobs/${jobId}/annotations`).then(({ body }) => {
                expect(body.shapes).to.have.length(0);
            });
        });
        // Discard the unsaved cuboid before reloading so the browser does not prompt for confirmation.
        cy.get('.cvat-annotation-header-undo-button').click();
        cy.get('.cvat-objects-sidebar-state-item').should('not.exist');
        cy.reload();
        cy.contains('[role="tab"]', 'Issues').click();
        cy.contains('.cvat-objects-sidebar-issue-item', 'Review this newly created cuboid')
            .should('not.contain.text', 'car · Shape');
    });

    it('keeps labels and marker hit areas within their panes near edges and after resizing', () => {
        let issueId;
        const viewport = [Cypress.config('viewportWidth'), Cypress.config('viewportHeight')];
        const checkLabels = () => cy.get('.cvat-canvas3d-issues .cvat-hidden-issue-label').should(($labels) => {
            $labels.each((_, label) => {
                const view = label.id.split('-').pop();
                const selector = view === 'perspective' ? view : `${view}view`;
                const canvas = label.ownerDocument.querySelector(`.cvat-canvas3d-${selector} canvas`);
                const pane = canvas.getBoundingClientRect();
                const rect = label.getBoundingClientRect();
                expect(rect.left, `${view} label left`).to.be.at.least(pane.left);
                expect(rect.right, `${view} label right`).to.be.at.most(pane.right);
                expect(rect.top, `${view} label top`).to.be.at.least(pane.top);
                expect(rect.bottom, `${view} label bottom`).to.be.at.most(pane.bottom);
            });
        });
        cy.getCookie('csrftoken').then((cookie) => cy.request({
            method: 'POST',
            url: '/api/issues',
            headers: { 'X-CSRFToken': cookie.value },
            body: {
                job: jobId,
                frame: 0,
                position: [0, 0, 1],
                message: 'Keep this long review label inside its own point cloud view',
            },
        }).then(({ body }) => { issueId = body.id; }));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.intercept('PATCH', `/api/issues/${issueId}`).as('moveToPaneEdge'));
        ['top', 'side', 'front'].forEach((view) => {
            cy.then(() => {
                cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click();
                cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
                const selector = `.cvat-canvas3d-issue-region[data-issue-id="${issueId}"][data-view="${view}"]`;
                cy.get(selector).then(($marker) => {
                    const marker = $marker[0];
                    const rect = marker.getBoundingClientRect();
                    const pane = marker.ownerDocument.querySelector(`.cvat-canvas3d-${view}view canvas`)
                        .getBoundingClientRect();
                    dragMarker(issueId, view, pane.right - 2 - (rect.left + rect.width / 2),
                        pane.bottom - 2 - (rect.top + rect.height / 2));
                    cy.wait('@moveToPaneEdge').its('response.statusCode').should('equal', 200);
                });
                checkLabels();
                cy.get(selector).should(($marker) => {
                    const marker = $marker[0];
                    const pane = marker.ownerDocument.querySelector(`.cvat-canvas3d-${view}view canvas`)
                        .getBoundingClientRect();
                    const outside = marker.ownerDocument.elementFromPoint(pane.right + 2, pane.bottom - 2);
                    expect(outside === marker, 'marker cannot intercept input in the next pane').to.equal(false);
                });
            });
        });
        cy.viewport(900, 650);
        checkLabels();
        cy.viewport(...viewport);
        checkLabels();
    });

    it('limits issue overlays to expanded panes and preserves drafts when switching views', () => {
        let issueId;
        cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => cy.getCookie('csrftoken').then((cookie) => {
            const headers = { 'X-CSRFToken': cookie.value };
            cy.request({
                method: 'PATCH',
                url: `/api/jobs/${jobId}/annotations?action=create`,
                headers,
                body: {
                    tags: [],
                    tracks: [],
                    shapes: [{
                        type: 'cuboid',
                        frame: 0,
                        label_id: body.results[0].id,
                        points: [0, 0, 1, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0],
                        attributes: [],
                        occluded: false,
                        z_order: 0,
                        rotation: 0,
                    }],
                },
            });
            cy.request({
                method: 'POST',
                url: '/api/issues',
                headers,
                body: {
                    job: jobId, frame: 0, position: [0, 0, 1], message: 'Review the expanded view',
                },
            }).then(({ body: issue }) => { issueId = issue.id; });
        }));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.get('.cvat-context-image-canvas').first().should('be.visible');
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-dialog input').type('Keep this comment');
        cy.then(() => {
            const marker = `.cvat-canvas3d-issue-region[data-issue-id="${issueId}"]`;
            cy.get(marker).should('have.length', 4);
            ['perspective', 'top', 'side', 'front'].forEach((view) => {
                const selector = view === 'perspective' ? view : `${view}view`;
                cy.get(`.cvat-canvas3d-${selector}`).closest('.cvat-canvas-grid-item')
                    .find('.cvat-grid-item-fullscreen-handler').click();
                cy.get(marker).should('have.length', 1).and('have.attr', 'data-view', view);
                cy.get('.cvat-issue-dialog').should('be.visible');
                cy.get('.cvat-issue-dialog input').should('have.value', 'Keep this comment');
                cy.get('.cvat-canvas-grid-fullscreen-item .cvat-grid-item-fullscreen-handler').click();
                cy.get(marker).should('have.length', 4);
            });
            cy.get('.cvat-context-image-wrapper').first().closest('.cvat-canvas-grid-item')
                .find('.cvat-grid-item-fullscreen-handler').click();
            cy.get('.cvat-canvas3d-issue-region').should('not.exist');
            cy.get('.cvat-canvas3d-issues .cvat-hidden-issue-label').should('not.exist');
            cy.get('.cvat-issue-dialog').should('not.be.visible');
            cy.get('.cvat-canvas-grid-fullscreen-item .cvat-grid-item-fullscreen-handler').click();
            cy.get('.cvat-issue-dialog input').should('have.value', 'Keep this comment');
        });
        cy.get('.cvat-issue-dialog-header [aria-label="close"]').click();
        cy.contains('[role="tab"]', 'Objects').click();
        cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID SHAPE').trigger('mouseover');
        rightClickCuboid();
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        cy.get('#issue_description').type('Keep this issue description');
        cy.get('.cvat-canvas3d-topview').closest('.cvat-canvas-grid-item')
            .find('.cvat-grid-item-fullscreen-handler').click();
        cy.get('#issue_description').should('be.visible').and('have.value', 'Keep this issue description');
        checkSimpleIssueForm();
        cy.get('.cvat-canvas-grid-fullscreen-item .cvat-grid-item-fullscreen-handler').click();
        cy.get('.cvat-context-image-wrapper').first().closest('.cvat-canvas-grid-item')
            .find('.cvat-grid-item-fullscreen-handler').click();
        cy.get('.cvat-create-issue-dialog').should('not.be.visible');
        cy.get('.cvat-canvas-grid-fullscreen-item .cvat-grid-item-fullscreen-handler').click();
        cy.get('#issue_description').should('have.value', 'Keep this issue description');
        checkSimpleIssueForm();
        cy.get('.cvat-create-issue-dialog-cancel-button').click();
    });

    it('rotates the scene while placing an issue without treating a drag as a point', () => {
        let shapeId;
        let before;
        let draftView;
        seedCuboid([0, 0, 1, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0]).then((id) => { shapeId = id; });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.get('.cvat-context-image-canvas').first().should('be.visible');
        cy.get('.cvat-issue-control:not(.cvat-disabled-canvas-control)').click();
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            viewSnapshot($canvas[0], shapeId).then((snapshot) => { before = snapshot.rotation; })
        ));
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => {
            const rect = $canvas[0].getBoundingClientRect();
            rotateScene($canvas[0], { clientX: rect.left + rect.width * 0.7, clientY: rect.top + rect.height * 0.3 });
        });
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            viewSnapshot($canvas[0], shapeId).then((snapshot) => {
                const difference = snapshot.rotation.reduce((sum, value, index) => (
                    sum + Math.abs(value - before[index])
                ), 0);
                expect(difference).to.be.greaterThan(0.01);
            })
        ));
        cy.get('.cvat-issue-control').should('have.class', 'cvat-active-canvas-control');
        cy.get('.cvat-create-issue-dialog').should('not.exist');
        // Even a drag ending at its starting point must remain navigation.
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            viewSnapshot($canvas[0], shapeId).then((snapshot) => ({ canvas: $canvas[0], ...snapshot }))
        )).then(({ canvas, point }) => { rotateScene(canvas, point, true); });
        cy.get('.cvat-create-issue-dialog').should('not.exist');
        cy.get('.cvat-issue-control').should('have.class', 'cvat-active-canvas-control');
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            viewSnapshot($canvas[0], shapeId).then((snapshot) => ({ canvas: $canvas[0], ...snapshot }))
        )).then(({ canvas, point }) => {
            const rect = canvas.getBoundingClientRect();
            cy.wrap(canvas).realClick({ x: point.clientX - rect.left, y: point.clientY - rect.top });
        });
        cy.get('.cvat-create-issue-dialog').should('be.visible');
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            settledPerspectiveSnapshot($canvas[0], shapeId).then((snapshot) => { draftView = snapshot; })
        ));
        // A follow-up double-click while entering the comment must not fit the scene.
        cy.get('.cvat-canvas3d-perspective canvas').realClick({ x: 50, y: 70, clickCount: 2 });
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            settledPerspectiveSnapshot($canvas[0], shapeId).then((snapshot) => {
                ['position', 'rotation'].forEach((property) => {
                    snapshot[property].forEach((value, index) => (
                        expect(value).to.be.closeTo(draftView[property][index], 1e-5)
                    ));
                });
                expect(snapshot.zoom).to.equal(draftView.zoom);
            })
        ));
        checkSimpleIssueForm();
        cy.get('.cvat-create-issue-dialog-cancel-button').click();
    });

    it('creates independent point and cuboid issues from the matching tools', () => {
        let shapeId;
        let trackId;
        const createdIssues = [];
        const shapePoints = [0.25, 0.5, 0.5, 0, 0, 0, 0.3, 0.3, 0.3, 0, 0, 0, 0, 0, 0, 0];
        const trackPoints = [0.75, ...shapePoints.slice(1)];
        cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => cy.getCookie('csrftoken').then((cookie) => (
            cy.request({
                method: 'PATCH',
                url: `/api/jobs/${jobId}/annotations?action=create`,
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    tags: [],
                    shapes: [{
                        type: 'cuboid',
                        frame: 0,
                        label_id: body.results[0].id,
                        points: shapePoints,
                        attributes: [],
                        occluded: false,
                        z_order: 0,
                        rotation: 0,
                    }],
                    tracks: [{
                        frame: 0,
                        label_id: body.results[0].id,
                        attributes: [],
                        shapes: [0, 2].map((frame) => ({
                            frame,
                            type: 'cuboid',
                            points: trackPoints,
                            attributes: [],
                            occluded: false,
                            outside: false,
                            z_order: 0,
                            rotation: 0,
                        })),
                    }],
                },
            }).then(({ body: annotations }) => {
                shapeId = annotations.shapes[0].id;
                trackId = annotations.tracks[0].id;
            })
        )));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            expect($canvas[0].getDrawnObjects()).to.have.length(2);
        });
        cy.get('.cvat-canvas3d-perspective .cvat-spinner-container').should('not.exist');
        cy.intercept('POST', '/api/issues**').as('explicitIssueTarget');

        function submitIssue(cuboidPoints) {
            checkSimpleIssueForm();
            cy.get('#issue_description').type('Check this annotation or location');
            cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
            cy.wait('@explicitIssueTarget').then(({ response }) => {
                if (cuboidPoints) {
                    expect(response.body.position).to.deep.equal(cuboidPoints);
                } else {
                    expect(response.body.position).to.have.length(3);
                }
                expect(response.statusCode).to.equal(201);
                expect(response.body.frame).to.equal(0);
                createdIssues.push(response.body);
            });
        }

        cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID SHAPE').trigger('mouseover');
        cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID SHAPE')
            .should('have.class', 'cvat-objects-sidebar-state-active-item');
        cy.get('.cvat-issue-control').click();
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            viewSnapshot($canvas[0], shapeId).then(({ point }) => ({ canvas: $canvas[0], point }))
        )).then(({ canvas, point }) => { clickReviewPoint(canvas, point); });
        submitIssue();
        activatePointIssueTool();
        cy.get('.cvat-canvas3d-topview canvas').then(($canvas) => (
            viewSnapshot($canvas[0], shapeId, 'top').then(({ clickPoints }) => ({ canvas: $canvas[0], clickPoints }))
        )).then(({ canvas, clickPoints }) => {
            const point = uncoveredCanvasPoint(canvas, clickPoints);
            expect(point, 'cuboid has an uncovered location for point placement').to.exist;
            clickReviewPoint(canvas, point);
        });
        submitIssue();

        // The right-clicked track wins over the prior shape selection.
        cy.then(() => { rightClickCuboid(trackId); });
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        cy.then(() => { submitIssue(trackPoints); });
        cy.then(() => { rightClickCuboid(shapeId); });
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        cy.then(() => { submitIssue(shapePoints); });

        ['top', 'side', 'front'].forEach((view) => {
            cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID TRACK').trigger('mouseover');
            cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID TRACK')
                .should('have.class', 'cvat-objects-sidebar-state-active-item');
            cy.then(() => { rightClickCuboid(trackId, view); });
            cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
            cy.then(() => { submitIssue(trackPoints); });
        });

        // A selected object must not provide a context menu for unrelated cloud points.
        cy.get('.cvat-canvas3d-perspective canvas').then(($canvas) => (
            viewCloudPoint($canvas[0]).then((point) => ({ canvas: $canvas[0], point }))
        )).then(({ canvas, point }) => {
            const rect = canvas.getBoundingClientRect();
            cy.wrap(canvas).trigger('contextmenu', point.clientX - rect.left, point.clientY - rect.top, {
                ...point, button: 2,
            });
        });
        cy.get('.cvat-canvas-context-menu').should('not.exist');

        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${createdIssues[3].id}`).click());
        getResizeHandles('top');
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${createdIssues[0].id}`).click());
        cy.get('.cvat-issue-dialog').should('be.visible');
    });
    it('saves a perspective view in Review and restores it in Standard 3D after geometry edits', () => {
        const cuboidPoints = [0, 0, 1, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0];
        let shapeId;
        let issueId;
        let originalPosition;
        let expected;
        let savedPosition;
        let savedView;
        seedCuboid(cuboidPoints).then((id) => { shapeId = id; });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=0`);
        cy.get('.cvat-canvas3d-perspective canvas').should('have.attr', 'data-frame-number', '0');
        const snapshot = () => cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            expect($canvas[0].getDrawnObjects().some(({ state }) => state.serverID === shapeId),
                'review cuboid is loaded').to.equal(true);
        }).then(($canvas) => (
            settledPerspectiveSnapshot($canvas[0], shapeId).then((state) => ({ canvas: $canvas[0], ...state }))
        ));
        snapshot().then(() => rightClickCuboid(shapeId));
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        cy.get('#issue_description').type('Restore this view of the cuboid');
        cy.intercept('POST', '/api/issues**').as('createIssueWithoutView');
        cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
        cy.wait('@createIssueWithoutView').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            expect(response.body.metadata).to.equal(null);
            issueId = response.body.id;
        });
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-restore-view').should('not.exist');
        snapshot().then(({ canvas, clickPoints, position }) => {
            originalPosition = position;
            const point = uncoveredCanvasPoint(canvas, clickPoints);
            expect(point, 'cuboid has an uncovered location to start rotating').to.exist;
            rotateScene(canvas, point);
            cy.wrap(canvas).trigger('wheel', {
                ...point, eventConstructor: 'WheelEvent', deltaY: -100, deltaMode: 0,
            });
        });
        cy.intercept('PATCH', '/api/issues/*').as('updateReviewIssue');
        resizeIssueRegion('top', 12, -6);
        cy.wait('@updateReviewIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(200);
            expect(response.body.metadata).to.equal(null);
            savedPosition = response.body.position;
            expect(savedPosition.slice(6, 9)).not.to.deep.equal(cuboidPoints.slice(6, 9));
        });
        snapshot().then((state) => {
            expected = state;
            expect(state.position).not.to.deep.equal(originalPosition);
        });
        cy.get('.cvat-issue-save-view').click();
        cy.wait('@updateReviewIssue').then(({ request, response }) => {
            expect(response.statusCode).to.equal(200);
            expect(request.body).not.to.have.property('position');
            expect(response.body.position).to.deep.equal(savedPosition);
            savedView = response.body.metadata.views.perspective;
            expect(savedView.format).to.equal('3d-perspective-v1');
            savedView.position.forEach((value, index) => expect(value).to.be.closeTo(expected.position[index], 1e-5));
            expect(savedView.up).to.deep.equal(expected.up);
            expect(savedView.zoom).to.equal(expected.zoom);
        });
        cy.get('.cvat-issue-restore-view').should('be.visible');
        cy.then(() => dragMarker(issueId, 'top', 8, -6, false, true));
        cy.wait('@updateReviewIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(200);
            expect(response.body.position).not.to.deep.equal(savedPosition);
            expect(response.body.metadata.views.perspective).to.deep.equal(savedView);
        });
        cy.reload();
        cy.changeWorkspace('Standard 3D');
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${issueId}`).click());
        cy.get('.cvat-issue-save-view').should('not.exist');
        cy.get('.cvat-issue-restore-view').should('be.visible').click();
        snapshot().then(({ position, rotation, zoom }) => {
            position.forEach((value, index) => expect(value).to.be.closeTo(savedView.position[index], 1e-5));
            rotation.forEach((value, index) => expect(value).to.be.closeTo(expected.rotation[index], 1e-5));
            expect(zoom).to.equal(expected.zoom);
        });
    });
    it('dismisses the orthographic cuboid menu by clicking outside or pressing Escape', () => {
        const points = [0.5, 0.5, 0.5, 0, 0, 0, 0.3, 0.3, 0.3, 0, 0, 0, 0, 0, 0, 0];
        const topCanvas = '.cvat-canvas3d-topview canvas';
        seedCuboid(points).then((id) => {
            cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
            cy.get('.cvat-canvas3d-perspective .cvat-spinner-container').should('not.exist');
            cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
            cy.get(topCanvas).should(([canvas]) => {
                const object = canvas.getDrawnObjects().find(({ state }) => state.serverID === id);
                expect(object?.cuboid.top.visible, 'visible cuboid projection').to.equal(true);
            });

            cy.get(topCanvas).rightclick('center');
            cy.get('.cvat-canvas-context-menu').should('be.visible');
            cy.get('.cvat-canvas3d-frontview canvas').click('center');
            cy.get('.cvat-canvas-context-menu').should('not.exist');

            cy.get(topCanvas).rightclick('center');
            cy.get('.cvat-canvas-context-menu').should('be.visible');
            cy.get('body').type('{esc}');
            cy.get('.cvat-canvas-context-menu').should('not.exist');
        });
    });

    it('creates precise quick issues for 3D properties, attributes and track identity', () => {
        const createdIssues = [];
        const shapePoints = [0.25, 0.5, 0.5, 0, 0, 0, 0.3, 0.3, 0.3, 0, 0, 0, 0, 0, 0, 0];
        const trackPoints = [0.75, ...shapePoints.slice(1)];
        cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => cy.getCookie('csrftoken').then((cookie) => (
            cy.request({
                method: 'PATCH',
                url: `/api/jobs/${jobId}/annotations?action=create`,
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    tags: [],
                    shapes: [{
                        type: 'cuboid',
                        frame: 0,
                        label_id: body.results.find((label) => label.name === 'car').id,
                        points: shapePoints,
                        attributes: [],
                        occluded: false,
                        z_order: 0,
                        rotation: 0,
                    }],
                    tracks: [{
                        frame: 0,
                        label_id: body.results.find((label) => label.name === 'car without attributes').id,
                        attributes: [],
                        shapes: [0, 2].map((frame) => ({
                            frame,
                            type: 'cuboid',
                            points: trackPoints,
                            attributes: [],
                            occluded: false,
                            outside: false,
                            z_order: 0,
                            rotation: 0,
                        })),
                    }],
                },
            })
        )));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            expect($canvas[0].getDrawnObjects()).to.have.length(2);
        });
        cy.get('.cvat-canvas3d-perspective .cvat-spinner-container').should('not.exist');

        function openMenu(objectType) {
            const text = `CUBOID ${objectType.toUpperCase()}`;
            cy.contains('.cvat-objects-sidebar-state-item', text).trigger('mouseover');
            cy.contains('.cvat-objects-sidebar-state-item', text)
                .should('have.class', 'cvat-objects-sidebar-state-active-item');
            rightClickCuboid();
            cy.get('.cvat-canvas-context-menu').should('be.visible');
        }

        function checkIssue(message, objectType) {
            cy.wait('@propertyIssue').then(({ request, response }) => {
                expect(request.body.message).to.equal(message);
                expect(response.statusCode).to.equal(201);
                expect(response.body.position).to.deep.equal(objectType === 'track' ? trackPoints : shapePoints);
                expect(response.body.metadata).to.equal(null);
                createdIssues.push(response.body.id);
                cy.request(`/api/comments?issue_id=${response.body.id}`).then(({ body }) => {
                    expect(body.results[0].message).to.equal(message);
                });
            });
        }

        cy.intercept({ method: 'POST', url: '/api/issues**', times: 1 }, {
            statusCode: 403, body: { detail: 'Test rejected Quick issue' },
        }).as('rejectedQuickIssue');
        openMenu('shape');
        cy.contains('.cvat-context-menu-item', 'Quick issue: incorrect rotation').click();
        cy.wait('@rejectedQuickIssue').its('response.statusCode').should('equal', 403);
        cy.contains('Could not open a new issue').should('be.visible');
        cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            expect($canvas[0].scene.getObjectByName('cvat-issue-cuboid-0')).not.to.exist;
        });

        cy.intercept('POST', '/api/issues**').as('propertyIssue');
        ['rotation', 'dimensions'].forEach((property) => {
            openMenu('shape');
            cy.contains('.cvat-context-menu-item', 'Quick issue: incorrect track identity').should('not.exist');
            cy.contains('.cvat-context-menu-item', `Quick issue: incorrect ${property}`).click();
            checkIssue(`Wrong ${property}`, 'shape');
        });

        ['visibility', 'condition'].forEach((attribute) => {
            openMenu('shape');
            cy.contains('.cvat-context-menu-item', 'Quick issue: specific attribute').trigger('mouseover');
            cy.contains('.ant-menu-submenu-popup:visible .cvat-context-menu-item', attribute)
                .should('have.text', attribute).click();
            checkIssue(`Wrong attribute: ${attribute}`, 'shape');
        });

        openMenu('track');
        cy.contains('.cvat-context-menu-item', 'Quick issue: specific attribute').should('not.exist');
        cy.contains('.cvat-context-menu-item', 'Quick issue: incorrect track identity').click();
        checkIssue('Wrong track identity', 'track');
        openMenu('track');
        cy.contains('.cvat-context-menu-item', 'Quick issue: incorrect attribute').click();
        checkIssue('Wrong attribute', 'track');

        // Presets should not crowd out the reviewer's custom recent descriptions.
        openMenu('shape');
        cy.contains('.cvat-context-menu-item', 'Open an issue ...').click();
        cy.get('#issue_description').type('Review the rear edge');
        cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
        checkIssue('Review the rear edge', 'shape');
        openMenu('shape');
        cy.contains('.cvat-context-menu-item', 'Quick issue ...').trigger('mouseover');
        cy.get('.cvat-quick-issue-from-latest-item:visible').should(($items) => {
            expect($items.text()).to.contain('Review the rear edge');
            expect($items.text()).not.to.match(/Wrong (rotation|dimensions|track identity|attribute)/);
        });
        cy.get('.cvat-canvas3d-perspective canvas').click(50, 50);
        cy.reload();
        cy.contains('[role="tab"]', 'Issues').click();
        cy.then(() => cy.get(`#cvat-objects-sidebar-issue-item-${createdIssues[2]}`).click());
        cy.get('.cvat-issue-dialog').should('contain.text', 'Wrong attribute: visibility');
        cy.get('.cvat-issue-dialog input').type('Use partially visible for this car');
        cy.get('.cvat-issue-dialog').contains('button', 'Comment').click();
        cy.get('.cvat-issue-dialog').contains('Use partially visible for this car').should('be.visible');
        cy.get('.cvat-issue-dialog').contains('button', 'Resolve').click();
    });
    it('places issues on cuboids and cloud points in docked and expanded orthographic views', () => {
        let trackId;
        const issueIds = [];
        const trackPoints = [0, 0, 1, 0.2, -0.15, 0.4, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0];
        cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => cy.getCookie('csrftoken').then((cookie) => (
            cy.request({
                method: 'PATCH',
                url: `/api/jobs/${jobId}/annotations?action=create`,
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    tags: [],
                    shapes: [],
                    tracks: [{
                        frame: 0,
                        label_id: body.results[0].id,
                        attributes: [],
                        shapes: [0, 2].map((frame) => ({
                            frame,
                            type: 'cuboid',
                            points: trackPoints,
                            attributes: [],
                            occluded: false,
                            outside: false,
                            z_order: 0,
                            rotation: 0,
                        })),
                    }],
                },
            }).then(({ body: annotations }) => { trackId = annotations.tracks[0].id; })
        )));
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        cy.get('.cvat-canvas3d-perspective canvas').should(($canvas) => {
            expect($canvas[0].getDrawnObjects()).to.have.length(1);
        });
        cy.get('.cvat-canvas3d-perspective .cvat-spinner-container').should('not.exist');
        cy.intercept('POST', '/api/issues**').as('orthographicIssue');
        // Keep existing labels from covering the locations used for subsequent reports.
        cy.contains('[role="tab"]', 'Issues').click();
        cy.get('.cvat-objects-sidebar-issues-toolbar').then(($toolbar) => {
            if ($toolbar.find('.cvat-issues-sidebar-shown-issues').length) {
                cy.get('.cvat-issues-sidebar-shown-issues').click();
            }
        });
        cy.contains('[role="tab"]', 'Objects').click();

        ['top', 'side', 'front'].forEach((view) => {
            const pane = `.cvat-canvas3d-${view}view`;
            [false, true].forEach((expanded) => {
                let clickPoint;
                cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID TRACK').trigger('mouseover');
                cy.contains('.cvat-objects-sidebar-state-item', 'CUBOID TRACK')
                    .should('have.class', 'cvat-objects-sidebar-state-active-item');
                if (expanded) {
                    cy.get(pane).closest('.cvat-canvas-grid-item').find('.cvat-grid-item-fullscreen-handler').click();
                }
                cy.get('body').type('n');
                cy.get(`${pane} canvas`).then(($canvas) => (
                    viewSnapshot($canvas[0], trackId, view).then(({ point }) => ({ canvas: $canvas[0], point }))
                )).then(({ canvas, point }) => {
                    clickPoint = {
                        ...point,
                        clientX: point.clientX + canvas.getBoundingClientRect().width * (expanded ? 0.12 : -0.12),
                    };
                    if (!expanded) {
                        // A drag, including one that returns to its start, must not place an issue.
                        rotateScene(canvas, clickPoint, true);
                        cy.get('.cvat-create-issue-dialog').should('not.exist');
                        cy.get('.cvat-issue-control').should('have.class', 'cvat-active-canvas-control');
                        const rect = canvas.getBoundingClientRect();
                        clickReviewPoint(canvas, { clientX: rect.left + 2, clientY: rect.top + 2 });
                        cy.get('.cvat-create-issue-dialog').should('not.exist');
                    }
                    clickReviewPoint(canvas, clickPoint);
                });
                cy.get('.cvat-create-issue-dialog').should('be.visible');
                checkSimpleIssueForm();
                cy.get(pane).then(($pane) => {
                    const bounds = $pane[0].getBoundingClientRect();
                    const gridBounds = $pane[0].closest('.cvat-canvas-grid-root').getBoundingClientRect();
                    cy.get('.cvat-create-issue-dialog').should(($dialog) => {
                        const rect = $dialog[0].getBoundingClientRect();
                        expect(rect.bottom, 'draft stays beside or above its source pane').to.be.at.most(bounds.bottom);
                        expect(rect.left, 'draft remains inside the grid').to.be.at.least(gridBounds.left);
                        expect(rect.right, 'draft remains inside the grid').to.be.at.most(gridBounds.right);
                    });
                });
                cy.get('#issue_description').type(`Check ${view} ${expanded ? 'expanded' : 'docked'} cuboid`);
                cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
                cy.wait('@orthographicIssue').then(({ response }) => {
                    expect(response.statusCode).to.equal(201);
                    expect(response.body.frame).to.equal(0);
                    expect(response.body.metadata).to.equal(null);
                    issueIds.push(response.body.id);
                    cy.get(`${pane} canvas`).then(($canvas) => (
                        viewSnapshot($canvas[0], trackId, view, response.body.position)
                    )).then(({ point, localPoint, clipDepth }) => {
                        expect(point.clientX).to.be.closeTo(clickPoint.clientX, 0.1);
                        expect(point.clientY).to.be.closeTo(clickPoint.clientY, 0.1);
                        expect(Math.max(...localPoint.map(Math.abs)), 'pin lies on the rotated cuboid surface')
                            .to.be.closeTo(0.5, 1e-5);
                        expect(Math.abs(clipDepth), 'pin lies in the visible depth slab').to.be.at.most(1);
                    });
                });
                if (expanded) {
                    cy.get('.cvat-canvas-grid-fullscreen-item .cvat-grid-item-fullscreen-handler').click();
                }
            });

            // Cloud feedback must stay unlinked, even while the track is selected.
            cy.get(`${pane} canvas`).trigger('wheel', 12, 40, { deltaY: 500 });
            cy.get('body').type('n');
            cy.get(`${pane} canvas`).then(($canvas) => (
                viewCloudPoint($canvas[0], view).then((point) => ({ canvas: $canvas[0], point }))
            )).then(({ canvas, point }) => { clickReviewPoint(canvas, point); });
            cy.get('.cvat-create-issue-dialog').should('be.visible');
            checkSimpleIssueForm();
            cy.get('#issue_description').type(`Check ${view} cloud point`);
            cy.get('.cvat-create-issue-dialog').contains('button', 'Submit').click();
            cy.wait('@orthographicIssue').then(({ response }) => {
                expect(response.statusCode).to.equal(201);
                cy.get(`${pane} canvas`).then(($canvas) => {
                    const cloud = $canvas[0].scene.children.find((child) => child.isPoints && child.visible);
                    const vertices = cloud.geometry.attributes.position;
                    const vector = cloud.position.clone();
                    const points = new Set(Array.from({ length: vertices.count }, (_, index) => (
                        vector.fromBufferAttribute(vertices, index).applyMatrix4(cloud.matrixWorld).toArray().join(',')
                    )));
                    expect(points.has(response.body.position.join(',')), 'pin uses an actual cloud point').to.equal(true);
                    return viewSnapshot($canvas[0], trackId, view, response.body.position);
                }).then(({ clipDepth }) => {
                    expect(Math.abs(clipDepth), 'cloud point is inside the visible depth slab').to.be.at.most(1);
                });
            });
        });

        cy.request(`/api/jobs/${jobId}/annotations`).then(({ body }) => {
            expect(body.tracks[0].shapes.every((shape) => (
                shape.points.every((value, index) => value === trackPoints[index])
            )), 'issue placement does not edit the cuboid').to.equal(true);
        });
        cy.contains('[role="tab"]', 'Issues').click();
        cy.get('.cvat-issues-sidebar-hidden-issues').click();
        cy.then(() => cy.get(`.cvat-canvas3d-issue-region[data-issue-id="${issueIds[0]}"]`).should('have.length', 4));
    });
});

context('2D review with shared canvas popups', () => {
    let taskId;
    let jobId;
    before(() => {
        cy.prepareUserSession();
        const { taskSpec, dataSpec } = defaultTaskSpec({
            taskName: '2D review popup regression',
            labelName: 'car',
            attributes: [{ name: 'visibility', type: 'Text', values: 'unknown' }],
            serverFiles: ['archive.zip'],
        });
        cy.headlessCreateTask(taskSpec, dataSpec).then((result) => {
            taskId = result.taskId;
            [jobId] = result.jobIds;
            cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review`);
        });
    });
    after(() => {
        if (taskId) cy.headlessDeleteTask(taskId);
    });
    it('creates, comments on and resolves an issue using the original 2D popups', () => {
        cy.get('.cvat-issue-control').should('not.have.class', 'cvat-disabled-canvas-control').click();
        cy.get('#cvat_canvas_wrapper').click('center');
        cy.get('.cvat-issue-restore-view').should('not.exist');
        cy.get('.cvat-create-issue-dialog').within(() => {
            cy.get('#issue_description').type('Check the 2D boundary');
            cy.contains('button', 'Submit').click();
        });
        cy.get('.cvat-hidden-issue-label').should('contain.text', 'Check the 2D boundary');
        cy.resolveIssue('.cvat-hidden-issue-label', 'Checked in 2D');
        cy.get('.cvat-issue-dialog').should('not.exist');
        cy.get('.cvat-hidden-issue-resolved-indicator').should('exist');
    });

    it('keeps the original 2D quick issue choices and creation behavior', () => {
        cy.request(`/api/labels?job_id=${jobId}`).then(({ body }) => cy.getCookie('csrftoken').then((cookie) => (
            cy.request({
                method: 'PATCH',
                url: `/api/jobs/${jobId}/annotations?action=create`,
                headers: { 'X-CSRFToken': cookie.value },
                body: {
                    tags: [],
                    tracks: [],
                    shapes: [{
                        type: 'rectangle',
                        frame: 0,
                        label_id: body.results[0].id,
                        points: [100, 100, 300, 300],
                        attributes: [],
                        occluded: false,
                        z_order: 0,
                        rotation: 0,
                    }],
                },
            })
        )));
        cy.reload();
        cy.get('#cvat_canvas_shape_1').trigger('mouseover');
        cy.get('#cvat_canvas_shape_1').trigger('mousemove');
        cy.get('#cvat_canvas_shape_1').rightclick();
        cy.get('.cvat-canvas-context-menu').should('be.visible').within(() => {
            cy.contains('Quick issue: incorrect position').should('exist');
            cy.contains('Quick issue: incorrect attribute').should('exist');
            cy.contains('Quick issue: incorrect rotation').should('not.exist');
            cy.contains('Quick issue: incorrect dimensions').should('not.exist');
            cy.contains('Quick issue: incorrect track identity').should('not.exist');
            cy.contains('Quick issue: specific attribute').should('not.exist');
            cy.intercept('POST', '/api/issues**').as('original2dQuickIssue');
            cy.contains('Quick issue: incorrect attribute').click();
        });
        cy.wait('@original2dQuickIssue').then(({ request, response }) => {
            expect(response.statusCode).to.equal(201);
            expect(request.body.message).to.equal('Wrong attribute');
            expect(response.body.position).to.have.length(10);
            expect(response.body.metadata).to.equal(null);
        });

        cy.createIssueFromObject(1, 'Open an issue ...', 'Wrong rotation');
        cy.contains('.cvat-hidden-issue-label', 'Wrong rotation').should('exist');
        cy.get('#cvat_canvas_shape_1').trigger('mouseover');
        cy.get('#cvat_canvas_shape_1').trigger('mousemove');
        cy.get('#cvat_canvas_shape_1').rightclick();
        cy.contains('.cvat-context-menu-item', 'Quick issue ...').trigger('mouseover');
        cy.contains('.cvat-quick-issue-from-latest-item:visible', 'Wrong rotation').should('be.visible');
    });
});
