// Copyright (C) 2021-2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { taskName } from '../../support/const';

context('Check "Open the task" button.', () => {
    const caseId = '45';

    before(() => {
        cy.prepareUserSession();
        cy.openTaskJob(taskName);
    });

    describe(`Testing case "${caseId}"`, () => {
        it('Open a menu. Press "Open the task". CVAT navigate to the task page.', () => {
            cy.interactMenu('Open the task');
            cy.get('.cvat-task-details').should('exist');
            cy.get('.cvat-task-job-list').should('exist');
            cy.get('.cvat-resource-breadcrumb [aria-current="page"]').focus();
            cy.contains('.ant-tooltip', taskName).should('be.visible');
            cy.url().should('include', '/tasks/');
        });
    });
});
