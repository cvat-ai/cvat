// Copyright (C) 2021-2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

Cypress.Commands.add('goToModelsList', () => {
    cy.browseWorkspace('Models');
    cy.url().should('include', '/models');
    cy.get('.cvat-models-page').should('exist');
});
