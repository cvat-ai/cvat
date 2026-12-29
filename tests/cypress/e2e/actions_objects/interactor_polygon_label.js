// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import * as allure from 'allure-js-commons';
import { defaultTaskSpec } from '../../support/default-specs';

context('Interactor mask conversion', () => {
    let taskId;
    let jobId;

    before(() => {
        const { taskSpec, dataSpec, extras } = defaultTaskSpec({
            taskName: 'Interactor mask conversion',
            labelName: 'Outline',
            labelType: 'polygon',
            serverFiles: ['image_main_task.zip'],
        });
        taskSpec.labels.push({ name: 'Flexible', type: 'any' });
        cy.prepareUserSession();
        cy.headlessCreateTask(taskSpec, dataSpec, extras).then((task) => {
            taskId = task.taskId;
            [jobId] = task.jobIds;
        });
    });

    after(() => {
        cy.headlessDeleteTask(taskId);
    });

    beforeEach(() => {
        allure.issue('https://github.com/cvat-ai/cvat/issues/9282');
        cy.intercept('HEAD', '**/lambda/functions*', { statusCode: 200 });
        cy.intercept('GET', '**/lambda/functions*', [{
            id: 'segment', name: 'Segment', kind: 'interactor', min_pos_points: 1, min_neg_points: 0,
        }]);
        cy.intercept('POST', '**/lambda/functions/segment*', {
            shapes: [{ type: 'mask', points: [0, 1600, 10, 10, 49, 49], attributes: [] }],
        });
        cy.visit(`/tasks/${taskId}/jobs/${jobId}`);
        cy.get('.cvat-tools-control').click();
    });

    function selectLabel(name) {
        cy.get('.cvat-tools-control-popover-content .cvat-label-selector-option').click();
        cy.contains('.ant-select-item-option', name).click();
    }

    it('Forces conversion for polygon labels without changing the preference for other labels', () => {
        function checkConversion(label, forced) {
            selectLabel(label);
            cy.get('.cvat-tools-interactor-setups .ant-switch').should(($toggle) => {
                expect($toggle.prop('disabled')).to.equal(forced);
                expect($toggle.attr('aria-checked')).to.equal(String(forced));
            });
        }

        checkConversion('Flexible', false);
        checkConversion('Outline', true);
        checkConversion('Flexible', false);
    });

    it('Shows approximation controls and creates a polygon from a mask for a polygon label', () => {
        selectLabel('Outline');
        cy.get('.cvat-tools-interact-button').click();
        cy.get('.cvat-canvas-container').click(350, 350);
        cy.get('.cvat-approx-poly-threshold-wrapper').should('be.visible');
        cy.get('.cvat-tools-control').click();
        cy.get('polygon.cvat_canvas_shape').should('exist');
    });
});
