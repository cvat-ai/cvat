// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { taskName, labelName } from '../../support/const_canvas3d';

context('Canvas 3D functionality. Interaction with cuboid via sidebar.', () => {
    const caseId = '78';
    const screenshotsPath = 'cypress/screenshots/canvas3d_functionality_2/case_78_canvas3d_functionality_cuboid_label.js';
    const cuboidCreationParams = {
        objectType: 'Shape',
        labelName,
        x: 480,
        y: 160,
    };
    const secondLabel = 'car';
    const secondLabelAdditionalAttrs = false;
    const secondLabelColorRed = 'ff0000';

    function expandDetails(item) {
        cy.get(item).find('.cvat-objects-sidebar-state-item-collapse .ant-collapse-item').then(($panel) => {
            if (!$panel.hasClass('ant-collapse-item-active')) {
                cy.wrap($panel).find('.ant-collapse-header').click();
            }
        });
        cy.get(item).find('.ant-collapse-content-active').should('be.visible');
    }

    before(() => {
        cy.prepareUserSession();
        cy.openTask(taskName);
        cy.addNewLabel({ name: secondLabel, color: secondLabelColorRed }, secondLabelAdditionalAttrs);
        cy.openJob();

        cy.wait(1000); // Waiting for the point cloud to display
        cy.customScreenshot('.cvat-canvas3d-perspective', 'canvas3d_perspective_before_all');
        ['topview', 'sideview', 'frontview'].forEach((view) => {
            cy.customScreenshot(`.cvat-canvas3d-${view}`, `canvas3d_${view}_before_all`);
        });
        cy.create3DCuboid(cuboidCreationParams);
    });

    describe(`Testing case "${caseId}"`, () => {
        it('Activate a cuboid on sidear.', () => {
            cy.get('#cvat-objects-sidebar-state-item-1').trigger('mouseover');
            cy.get('#cvat-objects-sidebar-state-item-1').should('have.class', 'cvat-objects-sidebar-state-active-item');

            cy.wait(1000); // Waiting for cuboid activation
            cy.customScreenshot('.cvat-canvas3d-perspective', 'canvas3d_perspective_after_activating_cuboid');
            cy.compareImagesAndCheckResult(
                `${screenshotsPath}/canvas3d_perspective_before_all.png`,
                `${screenshotsPath}/canvas3d_perspective_after_activating_cuboid.png`,
            );
            ['topview', 'sideview', 'frontview'].forEach((view) => {
                cy.customScreenshot(`.cvat-canvas3d-${view}`, `canvas3d_${view}_activating_cuboid`);
            });
            [
                ['canvas3d_topview_before_all.png', 'canvas3d_topview_activating_cuboid.png'],
                ['canvas3d_sideview_before_all.png', 'canvas3d_sideview_activating_cuboid.png'],
                ['canvas3d_frontview_before_all.png', 'canvas3d_frontview_activating_cuboid.png'],
            ].forEach(([viewBefore, viewAfterCuboidActivation]) => {
                cy.compareImagesAndCheckResult(
                    `${screenshotsPath}/${viewBefore}`,
                    `${screenshotsPath}/${viewAfterCuboidActivation}`,
                );
            });
        });

        it('Change a label via sidear.', () => {
            cy.get('#cvat-objects-sidebar-state-item-1')
                .find('.cvat-objects-sidebar-state-item-label-selector')
                .type(`${secondLabel}{Enter}`);
            cy.get('.ant-select-dropdown').should('not.be.visible');
            cy.get('#cvat-objects-sidebar-state-item-1')
                .find('.cvat-objects-sidebar-state-item-label-selector')
                .should('contain.text', secondLabel);
            cy.customScreenshot('.cvat-canvas3d-perspective', 'canvas3d_perspective_after_change_label_cuboid');
            cy.compareImagesAndCheckResult(
                `${screenshotsPath}/canvas3d_perspective_after_activating_cuboid.png`,
                `${screenshotsPath}/canvas3d_perspective_after_change_label_cuboid.png`,
            );
            ['topview', 'sideview', 'frontview'].forEach((view) => {
                cy.customScreenshot(`.cvat-canvas3d-${view}`, `canvas3d_${view}_change_label_cuboid`);
            });
            [
                ['canvas3d_topview_activating_cuboid.png', 'canvas3d_topview_change_label_cuboid.png'],
                ['canvas3d_sideview_activating_cuboid.png', 'canvas3d_sideview_change_label_cuboid.png'],
                ['canvas3d_frontview_activating_cuboid.png', 'canvas3d_frontview_change_label_cuboid.png'],
            ].forEach(([viewAfterCuboidActivation, viewAfterCuboidChangeLabel]) => {
                cy.compareImagesAndCheckResult(
                    `${screenshotsPath}/${viewAfterCuboidActivation}`,
                    `${screenshotsPath}/${viewAfterCuboidChangeLabel}`,
                );
            });
        });

        it('Lock/unlock a cuboid via sidear. The control points of the cuboid on the top/side/front view are locked/unlocked.', () => {
            cy.get('#cvat-objects-sidebar-state-item-1')
                .find('.cvat-object-item-button-lock')
                .click({ force: true }); // Lock the cuboid
            cy.get('.cvat-object-item-button-lock-enabled').should('exist');
            ['topview', 'sideview', 'frontview'].forEach((view) => {
                cy.customScreenshot(`.cvat-canvas3d-${view}`, `canvas3d_${view}_lock_cuboid`);
            });
            [
                ['canvas3d_topview_change_label_cuboid.png', 'canvas3d_topview_lock_cuboid.png'],
                ['canvas3d_sideview_change_label_cuboid.png', 'canvas3d_sideview_lock_cuboid.png'],
                ['canvas3d_frontview_change_label_cuboid.png', 'canvas3d_frontview_lock_cuboid.png'],
            ].forEach(([viewAfterCuboidChangeLabel, viewAfterCuboidLock]) => {
                cy.compareImagesAndCheckResult(
                    `${screenshotsPath}/${viewAfterCuboidChangeLabel}`,
                    `${screenshotsPath}/${viewAfterCuboidLock}`,
                );
            });
            cy.get('.cvat-object-item-button-lock-enabled').click({ force: true }); // Unlock the cuboid
            cy.get('.cvat-object-item-button-lock').should('exist').trigger('mouseout');
            ['topview', 'sideview', 'frontview'].forEach((view) => {
                cy.customScreenshot(`.cvat-canvas3d-${view}`, `canvas3d_${view}_unlock_cuboid`);
            });
            [
                ['canvas3d_topview_lock_cuboid.png', 'canvas3d_topview_unlock_cuboid.png'],
                ['canvas3d_sideview_lock_cuboid.png', 'canvas3d_sideview_unlock_cuboid.png'],
                ['canvas3d_frontview_lock_cuboid.png', 'canvas3d_frontview_unlock_cuboid.png'],
            ].forEach(([viewAfterCuboidLock, viewAfterCuboidUnlock]) => {
                cy.compareImagesAndCheckResult(
                    `${screenshotsPath}/${viewAfterCuboidLock}`,
                    `${screenshotsPath}/${viewAfterCuboidUnlock}`,
                );
            });
        });

        it('Switch occluded property for a cuboid via sidear. The cuboid on the perspective view are occluded.', () => {
            cy.get('#cvat-objects-sidebar-state-item-1')
                .find('.cvat-object-item-button-occluded')
                .click({ force: true }); // Switch occluded property
            cy.customScreenshot('.cvat-canvas3d-perspective', 'canvas3d_perspective_enable_occluded_cuboid');
            cy.compareImagesAndCheckResult(
                `${screenshotsPath}/canvas3d_perspective_after_activating_cuboid.png`,
                `${screenshotsPath}/canvas3d_perspective_enable_occluded_cuboid.png`,
            );
            cy.get('.cvat-object-item-button-occluded-enabled').click({ force: true }); // Switch occluded property again
            cy.customScreenshot('.cvat-canvas3d-perspective', 'canvas3d_perspective_disable_occluded_cuboid');
            cy.compareImagesAndCheckResult(
                `${screenshotsPath}/canvas3d_perspective_enable_occluded_cuboid.png`,
                `${screenshotsPath}/canvas3d_perspective_disable_occluded_cuboid.png`,
            );
        });

        it('Hide/unhide a cuboid via sidear. The cuboid on the perpective/top/side/front view be hidden/unhidden.', () => {
            cy.get('#cvat-objects-sidebar-state-item-1')
                .find('.cvat-object-item-button-hidden')
                .click({ force: true }); // Hide the cuboid
            cy.customScreenshot('.cvat-canvas3d-perspective', 'canvas3d_perspective_hide_cuboid');
            cy.compareImagesAndCheckResult(
                `${screenshotsPath}/canvas3d_perspective_disable_occluded_cuboid.png`,
                `${screenshotsPath}/canvas3d_perspective_hide_cuboid.png`,
            );
            ['topview', 'sideview', 'frontview'].forEach((view) => {
                cy.customScreenshot(`.cvat-canvas3d-${view}`, `canvas3d_${view}_hide_cuboid`);
            });
            [
                ['canvas3d_topview_unlock_cuboid.png', 'canvas3d_topview_hide_cuboid.png'],
                ['canvas3d_sideview_unlock_cuboid.png', 'canvas3d_sideview_hide_cuboid.png'],
                ['canvas3d_frontview_unlock_cuboid.png', 'canvas3d_frontview_hide_cuboid.png'],
            ].forEach(([viewAfterCuboidUnlock, viewAfterCuboidHide]) => {
                cy.compareImagesAndCheckResult(
                    `${screenshotsPath}/${viewAfterCuboidUnlock}`,
                    `${screenshotsPath}/${viewAfterCuboidHide}`,
                );
            });
            cy.get('.cvat-object-item-button-hidden-enabled').click({ force: true }); // Unhide the cuboid
            cy.customScreenshot('.cvat-canvas3d-perspective', 'canvas3d_perspective_unhide_cuboid');
            cy.compareImagesAndCheckResult(
                `${screenshotsPath}/canvas3d_perspective_hide_cuboid.png`,
                `${screenshotsPath}/canvas3d_perspective_unhide_cuboid.png`,
            );
            ['topview', 'sideview', 'frontview'].forEach((view) => {
                cy.customScreenshot(`.cvat-canvas3d-${view}`, `canvas3d_${view}_unhide_cuboid`);
            });
            [
                ['canvas3d_topview_hide_cuboid.png', 'canvas3d_topview_unhide_cuboid.png'],
                ['canvas3d_sideview_hide_cuboid.png', 'canvas3d_sideview_unhide_cuboid.png'],
                ['canvas3d_frontview_hide_cuboid.png', 'canvas3d_frontview_unhide_cuboid.png'],
            ].forEach(([viewAfterCuboidHide, viewAfterCuboidUnhide]) => {
                cy.compareImagesAndCheckResult(
                    `${screenshotsPath}/${viewAfterCuboidHide}`,
                    `${screenshotsPath}/${viewAfterCuboidUnhide}`,
                );
            });
        });

        it('Locks cuboid dimensions with the button and shortcut without locking the object.', () => {
            const item = '#cvat-objects-sidebar-state-item-1';
            const sizeInputs = `${item} .cvat-objects-sidebar-size-params input`;

            cy.get(item).trigger('mouseover', { force: true });
            cy.get(item).should('have.class', 'cvat-objects-sidebar-state-active-item');
            expandDetails(item);
            cy.get(sizeInputs).should('have.length', 3).and('not.be.disabled');
            cy.get(item).find('[aria-label="Lock dimensions"]').click();
            cy.get(item).find('[aria-label="Unlock dimensions"]').should('be.visible');
            cy.get(sizeInputs).each(($input) => cy.wrap($input).should('be.disabled'));
            cy.get(item).find('.cvat-object-item-button-lock-enabled').should('not.exist');

            cy.contains('.cvat-annotation-header-button', 'Undo').click();
            cy.get(item).find('[aria-label="Lock dimensions"]').should('be.visible');
            cy.get(sizeInputs).each(($input) => cy.wrap($input).should('not.be.disabled'));
            cy.contains('.cvat-annotation-header-button', 'Redo').click();
            cy.get(item).find('[aria-label="Unlock dimensions"]').should('be.visible');

            cy.get(item).trigger('mouseover', { force: true });
            cy.get('body').type('{shift}l');
            cy.get(item).find('[aria-label="Lock dimensions"]').should('be.visible');
            cy.get(sizeInputs).first().clear();
            cy.get(sizeInputs).first().type('2{enter}');
            cy.get(sizeInputs).first().should(($input) => expect(Number($input.val())).to.equal(2));
            cy.get(item).trigger('mouseover', { force: true });
            cy.get(item).focus();
            cy.get('body').type('{shift}l');
            cy.get(item).find('[aria-label="Unlock dimensions"]').should('be.visible');
            cy.get(sizeInputs).each(($input) => cy.wrap($input).should('be.disabled'));

            cy.get(item).find('.cvat-object-item-button-lock').click({ force: true });
            cy.get(item).find('[aria-label="Unlock dimensions"]').should('be.disabled');
            cy.get(item).trigger('mouseover', { force: true });
            cy.get('body').type('{shift}l');
            cy.get(item).find('[aria-label="Unlock dimensions"]').should('be.disabled');
            cy.get(item).find('.cvat-object-item-button-lock-enabled').click({ force: true });
            cy.get(item).find('[aria-label="Unlock dimensions"]').click();
            cy.get(sizeInputs).each(($input) => cy.wrap($input).should('not.be.disabled'));
        });

        it('Keeps a track’s dimensions locked when changing frames.', () => {
            cy.create3DCuboid({ ...cuboidCreationParams, objectType: 'Track' });
            const item = '#cvat-objects-sidebar-state-item-2';
            cy.get(item).should('contain.text', 'CUBOID TRACK');
            expandDetails(item);
            cy.get(item).find('[aria-label="Lock dimensions"]').click();
            cy.goCheckFrameNumber(1);
            cy.get(item).find('[aria-label="Unlock dimensions"]').should('be.visible');
            cy.get(item).find('.cvat-objects-sidebar-size-params input')
                .should('have.length', 3).each(($input) => cy.wrap($input).should('be.disabled'));
            cy.get(item).trigger('mouseover', { force: true });
            cy.get(item).should('have.class', 'cvat-objects-sidebar-state-active-item');
            cy.get(item).focus();
            cy.get('body').type('{shift}l');
            cy.get(item).find('[aria-label="Lock dimensions"]').should('be.visible');
            cy.get(item).find('.cvat-objects-sidebar-size-params input')
                .each(($input) => cy.wrap($input).should('not.be.disabled'));
        });
    });
});
