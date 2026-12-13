// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { defaultTaskSpec } from '../../support/default-specs';
import { generateString } from '../../support/utils';

context('Related image overlay and image filters', () => {
    let taskId = null;

    const serverFiles = [
        'images/with_related/image_0.png',
        'images/with_related/image_1.png',
        'images/with_related/image_2.png',
        'images/with_related/image_3.png',
        'images/with_related/related_images/image_0_png/30.png',
        'images/with_related/related_images/image_0_png/31.png',
        'images/with_related/related_images/image_0_png/33.png',
        'images/with_related/related_images/image_1_png/30.png',
        'images/with_related/related_images/image_2_png/32.png',
        'images/with_related/related_images/image_2_png/33.png',
        'images/with_related/related_images/image_2_png/34.png',
    ];

    before(() => {
        cy.visit('/auth/login');
        cy.headlessLogin();

        const { taskSpec, dataSpec, extras } = defaultTaskSpec({
            taskName: 'Related image overlay filter regression',
            labelName: 'Label',
            labelType: 'any',
            serverFiles,
        });

        cy.headlessCreateTask(taskSpec, dataSpec, extras).then((result) => {
            taskId = result.taskId;
            cy.visit(`/tasks/${taskId}/jobs/${result.jobIds[0]}`);
            cy.get('.cvat-canvas-container', { timeout: 60000 }).should('be.visible');
        });
    });

    after(() => {
        if (taskId !== null) {
            cy.headlessDeleteTask(taskId);
        }
    });

    it('preserves image filters when related overlay settings change', () => {
        cy.get('.cvat-context-image-wrapper').should('exist').and('be.visible');
        cy.get('.cvat-canvas-image-setups-trigger').click();

        cy.applyActionToSliders(
            '.cvat-image-setups-filters',
            ['.cvat-image-setups-gamma'],
            generateString(30, 'rightarrow'),
        );

        cy.get('.cvat-image-setups-gamma [role="slider"]')
            .should('have.attr', 'aria-valuenow', '1.3');

        cy.get('.cvat-image-setups-related-overlay-enabled')
            .find('input')
            .check({ force: true });

        cy.applyActionToSliders(
            '.cvat-canvas-image-setups-content',
            ['.cvat-image-setups-related-overlay-opacity'],
            generateString(10, 'rightarrow'),
        );

        cy.get('.cvat-image-setups-related-overlay-index').click();

        cy.get('.ant-select-item-option').should('have.length.at.least', 2);
        cy.get('.ant-select-item-option').eq(1).click();

        cy.get('.cvat-image-setups-gamma [role="slider"]')
            .should('have.attr', 'aria-valuenow', '1.3');

        cy.get('.cvat-notification-notice-image-processing-error')
            .should('not.exist');

        cy.get('.cvat-player-next-button').click();

        cy.get('.cvat-canvas-container').should('be.visible');

        cy.get('.cvat-context-image-wrapper').should('exist').and('be.visible');
        cy.get('.cvat-canvas-image-setups-trigger').click();

        cy.get('.cvat-image-setups-gamma [role="slider"]')
            .should('have.attr', 'aria-valuenow', '1.3');

        cy.get('.cvat-notification-notice-image-processing-error')
            .should('not.exist');
    });
});
