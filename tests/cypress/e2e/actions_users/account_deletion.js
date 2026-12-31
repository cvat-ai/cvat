// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

context('Account deletion requested by the user', () => {
    const suffix = Date.now();
    const password = 'StrongPass923!';
    const makeUser = (name) => ({
        username: `${name}_${suffix}`,
        firstName: 'Account',
        lastName: 'Deletion',
        email: `${name}_${suffix}@local.local`,
        password,
    });
    const user = makeUser('deletion_user');
    const owner = makeUser('deletion_owner');
    const member = makeUser('deletion_member');
    const organizationSlug = `del${suffix}`;

    function requestDeletion(username) {
        cy.intercept('POST', '/api/users/*/schedule_deletion**').as('scheduleDeletion');
        cy.get('.cvat-profile-delete-account-button').should('be.enabled').click();
        cy.get('.cvat-delete-account-modal').should('be.visible');
        cy.get('.cvat-delete-account-submit-button').should('be.disabled');
        cy.get('.cvat-delete-account-confirmation').type(username.slice(0, -1));
        cy.get('.cvat-delete-account-submit-button').should('be.disabled');
        cy.get('.cvat-delete-account-confirmation').type(username.slice(-1));
        cy.get('.cvat-delete-account-submit-button').should('be.enabled').click();
        return cy.wait('@scheduleDeletion').its('response.statusCode');
    }

    function submitLoginForm(username) {
        cy.get('#credential').should('be.visible').type(username);
        cy.get('#password').should('be.visible').type(password);
        cy.get('.cvat-credentials-action-button').should('be.visible').click();
    }

    before(() => {
        cy.visit('/auth/login');
        for (const newUser of [user, owner, member]) {
            cy.headlessCreateUser(newUser);
        }
    });

    after(() => {
        cy.headlessLogout();
        cy.task('getAuthHeaders').then((authHeaders) => {
            cy.deleteOrganizations(authHeaders, [organizationSlug]);
            cy.deleteUsers(authHeaders, [user.username, owner.username, member.username]);
        });
        cy.headlessLogout();
    });

    describe('Nothing blocks the deletion', () => {
        before(() => {
            cy.headlessLogin({ ...user, nextURL: '/profile' });
        });

        it('Request the deletion', () => {
            cy.get('.cvat-profile-delete-account-card')
                .invoke('text')
                .should('match', /You have \d+ days? to change your mind/);
            requestDeletion(user.username).should('equal', 202);
            cy.url().should('include', '/auth/login');
            cy.get('.cvat-notification-notice-account-deletion-scheduled')
                .should('be.visible')
                .and('contain.text', 'Your account is scheduled for deletion');
        });

        it('Leave the "Cancel deletion" screen without a session', () => {
            submitLoginForm(user.username);
            cy.get('.cvat-pending-deletion').should('be.visible').and('contain.text', user.username);
            cy.get('.cvat-pending-deletion-leave-button').click();
            cy.get('.cvat-pending-deletion').should('not.exist');
            cy.get('#credential').should('be.visible');

            cy.visit('/profile');
            cy.url().should('include', '/auth/login');
            cy.get('#credential').should('be.visible');
        });

        it('Return to the login form when the cancellation is rejected', () => {
            cy.intercept('POST', '/api/auth/account-deletion/cancel**', (req) => {
                req.body = { ticket: 'invalid' };
            }).as('cancelDeletion');
            submitLoginForm(user.username);
            cy.get('.cvat-pending-deletion-cancel-button').should('be.visible').click();
            cy.wait('@cancelDeletion').its('response.statusCode').should('equal', 400);
            cy.get('.cvat-pending-deletion-failed')
                .should('be.visible')
                .and('contain.text', 'The ticket is invalid');
            cy.get('.cvat-pending-deletion-sign-in-button').click();
            cy.get('.cvat-pending-deletion-failed').should('not.exist');
            cy.get('#credential').should('be.visible');
        });

        it('Cancel the deletion and sign in again', () => {
            cy.intercept('POST', '/api/auth/account-deletion/cancel**').as('cancelDeletion');
            submitLoginForm(user.username);
            cy.get('.cvat-pending-deletion-cancel-button').should('be.visible').click();
            cy.wait('@cancelDeletion').its('response.statusCode').should('equal', 204);
            cy.get('.cvat-notification-notice-account-deletion-cancelled').should('be.visible');
            submitLoginForm(user.username);
            cy.get('.cvat-profile-page-welcome').should('contain.text', user.username);
        });
    });

    describe('The user owns an organization with another member', () => {
        before(() => {
            cy.headlessLogin({ ...owner, nextURL: '/profile' });
            cy.headlessCreateOrganization({ slug: organizationSlug });
            cy.window().then(($win) => cy.wrap($win.cvat.server.request('/api/invitations', {
                method: 'POST',
                params: { org: organizationSlug },
                data: { email: member.email, role: 'worker' },
            })));
        });

        it('The dialog lists the organization, the link opens its page', () => {
            requestDeletion(owner.username).should('equal', 409);
            cy.get('.cvat-delete-account-blocked-modal').should('be.visible');
            cy.get('.cvat-delete-account-subscriptions').should('not.exist');
            cy.get('.cvat-delete-account-organizations .cvat-delete-account-blocker')
                .should('have.length', 1)
                .and('contain.text', organizationSlug)
                .and('contain.text', '1 other member');
            cy.contains('.cvat-delete-account-blocker a', organizationSlug).click();
            cy.url().should('include', '/organization');
            cy.get('.cvat-organization-page').should('contain.text', organizationSlug);
        });
    });
});
