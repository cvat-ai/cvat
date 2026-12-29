// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { defaultTaskSpec } from '../../support/default-specs';

// https://github.com/cvat-ai/cvat/pull/11699
context('3D review conflicts', { browser: '!firefox' }, () => {
    const toggle = '.cvat-objects-sidebar-issues-toolbar .cvat-objects-sidebar-show-ground-truth';
    let taskId;
    let jobId;

    function cuboid(labelName, frame, x) {
        return {
            objectType: 'shape',
            type: 'cuboid',
            labelName,
            frame,
            points: [x, 0, 0.5, 0, 0, 0, 0.7, 0.55, 0.6, 0, 0, 0, 0, 0, 0, 0],
        };
    }

    const missing = cuboid('car', 1, 1);

    before(() => {
        cy.prepareUserSession();
        const { taskSpec, dataSpec } = defaultTaskSpec({
            taskName: '3D review conflicts',
            labelName: 'car',
            labelType: 'cuboid',
            serverFiles: ['test_canvas3d.zip'],
        });
        taskSpec.labels.push({ name: 'van', type: 'cuboid', attributes: [] });
        cy.headlessCreateTask(taskSpec, dataSpec).then((task) => {
            taskId = task.taskId;
            [jobId] = task.jobIds;
            return cy.headlessCreateJob({
                task_id: taskId, type: 'ground_truth', frame_selection_method: 'manual', frames: [0, 1],
            });
        }).then(({ jobId: gtJobId }) => {
            cy.headlessCreateObjects([cuboid('van', 0, 0), cuboid('car', 0, -1)], jobId);
            cy.headlessCreateObjects([cuboid('car', 0, 0), missing], gtJobId);
            cy.headlessUpdateJob(gtJobId, { stage: 'acceptance', state: 'completed' });
            cy.headlessUpdateJob(jobId, { stage: 'validation', state: 'in progress' });
        });

        cy.window().then(async ({ cvat }) => {
            const { data } = await cvat.server.request(`/api/quality/settings?task_id=${taskId}`);
            const rule = data.results[0].requirements.find((item) => item.annotation_type === 'cuboid');
            await cvat.server.request(`/api/quality/settings/requirements/${rule.id}`, {
                method: 'PATCH', data: { enabled: true },
            });
            const { data: report } = await cvat.server.request('/api/quality/reports', {
                method: 'POST', data: { task_id: taskId },
            });
            await cvat.requests.listen(report.rq_id);
        });
    });

    after(() => {
        if (taskId) cy.headlessDeleteTask(taskId);
    });

    beforeEach(() => {
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?defaultWorkspace=review&frame=0`);
        cy.contains('[role="tab"]', 'Issues').click();
        cy.get(toggle).click();
        cy.get('.cvat-conflict-label').should('have.length', 2);
    });

    it('shows only the mismatched pair in the orthographic views when selecting a conflict', () => {
        cy.get('.cvat-conflict-label[aria-label="Extra annotation"]').should('be.visible');
        const mismatch = '.cvat-conflict-label[aria-label="Mismatching label"]';
        cy.get(mismatch).click();
        cy.get(mismatch).trigger('mouseout');
        cy.contains('.cvat-objects-sidebar-item-active', 'Mismatching label').should('be.visible');
        cy.get('.cvat-canvas3d-perspective canvas').should(([canvas]) => {
            const objects = canvas.getDrawnObjects();
            expect(objects).to.have.length(3);
            ['top', 'side', 'front'].forEach((view) => {
                const visible = objects.filter(({ cuboid: mesh }) => mesh[view].visible);
                expect(visible.map(({ state }) => state.label.name), view).to.have.members(['car', 'van']);
                expect(visible.some(({ state }) => state.isGroundTruth), view).to.equal(true);
            });
        });

        cy.get(toggle).click();
        cy.get('.cvat-conflict-label').should('not.exist');
    });

    it('navigates to a missing annotation and creates a quick issue at the Ground Truth cuboid', () => {
        cy.get('.cvat-issues-sidebar-next-frame').click();
        cy.checkFrameNum(missing.frame);
        cy.contains('.cvat-objects-sidebar-conflict-item[role="button"]', 'Missing annotation').click();
        cy.get('.cvat-canvas3d-topview canvas').rightclick('center');
        cy.intercept('POST', '/api/issues**').as('createIssue');
        cy.contains('.cvat-quick-issue-from-conflict', 'Missing annotation').click();
        cy.wait('@createIssue').then(({ response }) => {
            expect(response.statusCode).to.equal(201);
            expect(response.body.frame).to.equal(missing.frame);
            expect(response.body.position).to.deep.equal(missing.points);
        });
        cy.contains('.cvat-objects-sidebar-issue-item', 'Missing annotation').should('be.visible');
    });
});
