// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { defaultTaskSpec } from '../../support/default-specs';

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

function projectPoint(point, camera, bounds) {
    const projected = point.clone().project(camera);
    return {
        clientX: bounds.left + ((projected.x + 1) / 2) * bounds.width,
        clientY: bounds.top + ((1 - projected.y) / 2) * bounds.height,
    };
}

function perform(view, target, destination) {
    const selector = `.cvat-canvas3d-${view}view canvas`;
    return cy.get(selector).should(([canvas]) => {
        expect(canvas.scene.getObjectByName('2DRotationHelper')).to.exist;
        expect(canvas.scene.getObjectByName('2DResizeHelper_0')).to.exist;
    }).then(([canvas]) => afterRender(canvas, (camera) => {
        const { cuboid } = canvas.getDrawnObjects()[0];
        const mesh = cuboid[view];
        const bounds = canvas.getBoundingClientRect();
        const center = projectPoint(mesh.getWorldPosition(mesh.position.clone()), camera, bounds);
        let from = center;
        let axis = null;
        let signs = null;

        if (target === 'rotation') {
            const helper = canvas.scene.getObjectByName('2DRotationHelper');
            from = projectPoint(helper.getWorldPosition(helper.position.clone()), camera, bounds);
        } else if (target !== 'body') {
            const helpers = [];
            canvas.scene.traverse((object) => {
                const match = /^2DResizeHelper_(\d+)$/.exec(object.name);
                if (!object.isSprite || !match) return;
                const index = Number(match[1]);
                if (target === 'corner' ? index >= 8 : index < 8) return;
                const world = object.getWorldPosition(object.position.clone());
                const local = mesh.worldToLocal(world.clone());
                const point = projectPoint(world, camera, bounds);
                if (canvas.ownerDocument.elementFromPoint(point.clientX, point.clientY) !== canvas) return;
                helpers.push({ point, local, distance: camera.position.distanceTo(world) });
            });
            helpers.sort((a, b) => a.distance - b.distance);
            expect(helpers, `visible ${target} resize handle`).not.to.be.empty;
            from = helpers[0].point;
            signs = helpers[0].local.toArray().map((value) => (Math.abs(value) < 1e-6 ? 0 : Math.sign(value)));
            if (target === 'side') {
                axis = ['x', 'y', 'z'].find((name) => Math.abs(helpers[0].local[name]) < 1e-6);
                expect(axis, 'axis parallel to the selected side').to.exist;
            }
        }

        expect(canvas.ownerDocument.elementFromPoint(from.clientX, from.clientY), `${target} is unobstructed`)
            .to.equal(canvas);
        const to = destination(from, center);
        const toWorld = (point) => mesh.position.clone().set(
            ((point.clientX - bounds.left) / bounds.width) * 2 - 1,
            1 - ((point.clientY - bounds.top) / bounds.height) * 2,
            0,
        ).unproject(camera);
        const delta = mesh.parent.worldToLocal(toWorld(to)).sub(mesh.parent.worldToLocal(toWorld(from))).toArray();
        const rotationCenter = {
            clientX: bounds.left + canvas.offsetLeft + canvas.offsetWidth / 2,
            clientY: bounds.top + canvas.offsetTop + canvas.offsetHeight / 2,
        };
        const cross = (from.clientX - rotationCenter.clientX) * (to.clientY - rotationCenter.clientY) -
            (from.clientY - rotationCenter.clientY) * (to.clientX - rotationCenter.clientX);
        return {
            canvas, from, to, axis, signs, delta, rotationSign: -Math.sign(cross),
        };
    })).then(({
        canvas, from, to, axis, signs, delta, rotationSign,
    }) => {
        const mouse = { eventConstructor: 'MouseEvent', button: 0, detail: 1 };
        cy.wrap(canvas).trigger('mousedown', { ...mouse, ...from, buttons: 1 });
        cy.then(() => afterRender(canvas, () => undefined));
        cy.wrap(canvas).trigger('mousemove', { ...mouse, ...to, buttons: 1 });
        cy.then(() => afterRender(canvas, () => undefined));
        cy.wrap(canvas).trigger('mouseup', { ...mouse, ...to, buttons: 0 });
        return cy.wrap({
            axis, signs, delta, rotationSign,
        });
    });
}

context('3D cuboid editing in orthographic views', { browser: '!firefox' }, () => {
    let taskId;
    let jobId;
    beforeEach(() => {
        cy.prepareUserSession();
        const { taskSpec, dataSpec } = defaultTaskSpec({
            taskName: '3D orthographic cuboid editing',
            labelName: 'cuboid',
            serverFiles: ['test_canvas3d.zip'],
        });
        cy.headlessCreateTask(taskSpec, dataSpec).then((result) => {
            taskId = result.taskId;
            [jobId] = result.jobIds;
        });
        cy.then(() => cy.visit(`/tasks/${taskId}/jobs/${jobId}`));
        cy.create3DCuboid({
            objectType: 'Shape', labelName: 'cuboid', x: 480, y: 160,
        });
        cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
        cy.get('#cvat-objects-sidebar-state-item-1').should('have.class', 'cvat-objects-sidebar-state-active-item');
    });

    afterEach(() => {
        if (taskId) cy.headlessDeleteTask(taskId);
        taskId = undefined;
    });

    [
        { view: 'top', hiddenAxis: 2 },
        { view: 'side', hiddenAxis: 1 },
        { view: 'front', hiddenAxis: 0 },
    ].forEach(({ view, hiddenAxis }) => {
        it(`moves, resizes and rotates a cuboid in the ${view} view`, () => {
            const canvasSelector = `.cvat-canvas3d-${view}view canvas`;
            let previousPoints;
            let savedPoints;
            const moveDestination = (from) => ({ clientX: from.clientX + 14, clientY: from.clientY + 11 });
            const resizeDestination = (from, center) => {
                const dx = from.clientX - center.clientX;
                const dy = from.clientY - center.clientY;
                const length = Math.hypot(dx, dy);
                expect(length, 'resize handle is away from the center').to.be.greaterThan(0);
                return { clientX: from.clientX + (dx / length) * 20, clientY: from.clientY + (dy / length) * 20 };
            };
            // drag in both directions to catch possible regressions, should only resize in one
            const sideResizeDestination = (from, center) => {
                const outward = resizeDestination(from, center);
                return {
                    clientX: outward.clientX - (outward.clientY - from.clientY) * 0.5,
                    clientY: outward.clientY + (outward.clientX - from.clientX) * 0.5,
                };
            };
            const rotationDestination = (from, center) => ({
                clientX: from.clientX - (from.clientY - center.clientY) * 0.3,
                clientY: from.clientY + (from.clientX - center.clientX) * 0.3,
            });
            const capturePoints = () => cy.get(canvasSelector).should(([canvas]) => {
                expect(canvas.getDrawnObjects()).to.have.length(1);
            }).then(([canvas]) => {
                previousPoints = [...canvas.getDrawnObjects()[0].state.points];
            });
            const checkPoints = (check) => cy.get(canvasSelector).should(([canvas]) => {
                const { state } = canvas.getDrawnObjects()[0];
                check(state.points);
            });

            cy.get(canvasSelector).trigger('wheel', { deltaY: 300 });

            capturePoints();
            checkPoints((points) => {
                points.slice(3, 6).forEach((rotation) => expect(rotation).to.be.closeTo(0, 1e-6));
            });
            perform(view, 'body', moveDestination).then(({ delta }) => checkPoints((points) => {
                [0, 1, 2].filter((axis) => axis !== hiddenAxis).forEach((axis) => {
                    expect((points[axis] - previousPoints[axis]) * Math.sign(delta[axis]), `move axis ${axis}`)
                        .to.be.greaterThan(1e-6);
                });
                expect(points[hiddenAxis]).to.be.closeTo(previousPoints[hiddenAxis], 1e-6);
                expect(points.slice(3, 9)).to.deep.equal(previousPoints.slice(3, 9));
            }));

            capturePoints();
            perform(view, 'corner', resizeDestination).then(({ signs }) => checkPoints((points) => {
                [0, 1, 2].filter((axis) => axis !== hiddenAxis).forEach((axis) => {
                    expect(points[6 + axis], `corner resize axis ${axis}`).to.be.greaterThan(previousPoints[6 + axis]);
                    expect(points[axis] - signs[axis] * (points[6 + axis] / 2), `opposite corner axis ${axis}`)
                        .to.be.closeTo(previousPoints[axis] - signs[axis] * (previousPoints[6 + axis] / 2), 1e-6);
                });
                expect(points[6 + hiddenAxis]).to.be.closeTo(previousPoints[6 + hiddenAxis], 1e-6);
                expect(points.slice(3, 6)).to.deep.equal(previousPoints.slice(3, 6));
            }));

            capturePoints();
            perform(view, 'side', sideResizeDestination).then(({ axis: parallelAxis, signs, delta }) => {
                const unchangedAxis = ['x', 'y', 'z'].indexOf(parallelAxis);
                const changedAxis = [0, 1, 2].find((axis) => axis !== hiddenAxis && axis !== unchangedAxis);
                expect(Math.abs(delta[unchangedAxis]), 'drag distance along the side').to.be.greaterThan(1e-6);
                expect(Math.abs(delta[changedAxis]), 'drag distance away from the side').to.be.greaterThan(1e-6);
                return checkPoints((points) => {
                    expect(points[6 + changedAxis]).to.be.greaterThan(previousPoints[6 + changedAxis]);
                    expect(points[6 + unchangedAxis]).to.be.closeTo(previousPoints[6 + unchangedAxis], 1e-6);
                    expect(points[6 + hiddenAxis]).to.be.closeTo(previousPoints[6 + hiddenAxis], 1e-6);
                    [-1, 1].forEach((sign) => {
                        expect(points[unchangedAxis] + sign * (points[6 + unchangedAxis] / 2), 'adjacent side')
                            .to.be.closeTo(
                                previousPoints[unchangedAxis] + sign * (previousPoints[6 + unchangedAxis] / 2),
                                1e-6,
                            );
                    });
                    expect(points[hiddenAxis]).to.be.closeTo(previousPoints[hiddenAxis], 1e-6);
                    expect(points[changedAxis] - signs[changedAxis] * (points[6 + changedAxis] / 2))
                        .to.be.closeTo(
                            previousPoints[changedAxis] - signs[changedAxis] * (previousPoints[6 + changedAxis] / 2),
                            1e-6,
                        );
                    expect(points.slice(3, 6)).to.deep.equal(previousPoints.slice(3, 6));
                });
            });

            capturePoints();
            perform(view, 'rotation', rotationDestination).then(({ rotationSign }) => checkPoints((points) => {
                expect(rotationSign).not.to.equal(0);
                expect((points[3 + hiddenAxis] - previousPoints[3 + hiddenAxis]) * rotationSign)
                    .to.be.greaterThan(1e-6);
                [0, 1, 2].filter((axis) => axis !== hiddenAxis).forEach((axis) => {
                    expect(points[3 + axis]).to.be.closeTo(previousPoints[3 + axis], 1e-6);
                });
                expect(points.slice(0, 3)).to.deep.equal(previousPoints.slice(0, 3));
                expect(points.slice(6, 9)).to.deep.equal(previousPoints.slice(6, 9));
            })).then(([canvas]) => {
                savedPoints = [...canvas.getDrawnObjects()[0].state.points];
            });

            cy.saveJob();
            cy.reload();
            cy.get(canvasSelector).should(([canvas]) => {
                expect(canvas.getDrawnObjects()).to.have.length(1);
                const { state } = canvas.getDrawnObjects()[0];
                expect(state.points).to.have.length(savedPoints.length);
                state.points.forEach((point, index) => expect(point).to.be.closeTo(savedPoints[index], 1e-6));
            });
        });
    });
});
