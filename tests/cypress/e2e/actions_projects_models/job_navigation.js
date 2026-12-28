// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { breadcrumb, browseButton, setupNavigation } from '../../support/navigation';

context('Job navigation', () => {
    const resources = setupNavigation();
    const { projectName, projectTaskName, standaloneTaskName } = resources;
    const queue = '[aria-label="Job navigation"]';
    const builder = '.cvat-resource-page-filters-builder';
    const firstJob = '[aria-label="First job"]';
    const previousLink = 'a[aria-label="Previous job"]';
    const nextLink = 'a[aria-label="Next job"]';
    const lastJob = '[aria-label="Last job"]';
    const filterButton = `${queue} button[aria-label="Filter jobs"]`;

    function jobIdsInDefaultOrder(jobIds) {
        return [...jobIds].sort((a, b) => b - a);
    }

    function visitJobDirectly(path) {
        // With test isolation disabled, revisiting the same URL can retain the previous job queue.
        cy.visit(path, {
            onBeforeLoad: (win) => win.history.replaceState(null, ''),
        });
    }

    // https://github.com/cvat-ai/cvat/pull/11627
    it('closes the job filter when opening another menu', () => {
        const { taskId, jobIds: [first] } = resources.projectTask;
        visitJobDirectly(`/tasks/${taskId}/jobs/${first}`);
        cy.get(filterButton).click();
        cy.get(builder).should('be.visible');
        cy.get(browseButton).click();
        cy.get('.cvat-workspace-browse-menu').should('be.visible');
        cy.get(filterButton).should('have.attr', 'aria-expanded', 'false');
        cy.get(builder).should('not.exist');
        cy.get(browseButton).click();

        cy.get(filterButton).click();
        cy.get(builder).should('be.visible');
        cy.get('.cvat-annotation-header-menu-button').click();
        cy.get('.cvat-annotation-menu').should('be.visible');
        cy.get(builder).should('not.exist');
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    it('opens the first job in the default task list at the start of the queue', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        cy.visit(`/tasks/${taskId}`);
        const links = '.cvat-task-job-list .cvat-job-item a';
        cy.get(links).first().should('have.text', `Job #${first}`).click();

        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        cy.get(queue).find('button[aria-label="Previous job"]').should('be.disabled');
        cy.get(queue).find(nextLink).should('have.attr', 'href', `/tasks/${taskId}/jobs/${second}`).click();
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2');
        cy.get(queue).find('button[aria-label="Next job"]').should('be.disabled');
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    it('jumps to both ends of a filtered queue spanning multiple tasks', () => {
        const { projectTask, standaloneTask } = resources;
        const first = Math.max(...standaloneTask.jobIds);
        const last = Math.min(...projectTask.jobIds);
        const bounds = `${builder} input[role="spinbutton"]`;
        visitJobDirectly(`/tasks/${standaloneTask.taskId}/jobs/${first}`);
        cy.get(filterButton).click();
        cy.get(builder).contains('.ant-select-selector', '==').click();
        cy.get('.ant-select-dropdown:visible').contains('.ant-select-item-option-content', 'Between').click();
        cy.get(bounds).first().type(`{selectall}{backspace}${projectTask.taskId}`);
        cy.get(bounds).last().type(`{selectall}{backspace}${standaloneTask.taskId}`);
        cy.get(bounds).last().blur();
        cy.get(builder).contains('button', 'Apply').click();

        cy.get(queue).find('[role="status"]').should('have.text', '1 of 4');
        cy.get(queue).find(firstJob).should('be.disabled');
        cy.get(queue).find(lastJob).click();
        cy.location('pathname').should('equal', `/tasks/${projectTask.taskId}/jobs/${last}`);
        cy.get(queue).find('[role="status"]').should('have.text', '4 of 4').and('have.attr', 'aria-busy', 'false');
        cy.get(queue).find(lastJob).should('be.disabled');
        cy.get(queue).find(firstJob).realHover();
        cy.get(queue).find(firstJob).should('have.attr', 'href', `/tasks/${standaloneTask.taskId}/jobs/${first}`);
        cy.get(queue).find(firstJob).click();
        cy.location('pathname').should('equal', `/tasks/${standaloneTask.taskId}/jobs/${first}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 4');
    });

    // https://github.com/cvat-ai/cvat/pull/11627#discussion_r5075240517
    it('keeps playback shortcuts available when a job arrow has focus', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [, jobId] = jobIdsInDefaultOrder(jobIds);
        const path = `/tasks/${taskId}/jobs/${jobId}`;
        visitJobDirectly(`${path}?frame=0`);
        cy.checkFrameNum(0);

        cy.get(queue).find(previousLink).focus();
        cy.realPress(['Shift', 'Space']);
        cy.location('pathname').should('equal', path);
        cy.get(queue).find(previousLink).should('have.focus');
        cy.realPress('Space');
        cy.checkFrameNum(1);
        cy.location('pathname').should('equal', path);
    });

    it('starts with the default job queue when opening a filtered task job list item', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        const filter = JSON.stringify({ '==': [{ var: 'id' }, second] });
        const search = new URLSearchParams({ sort: 'id', filter });
        cy.visit(`/tasks/${taskId}?${search}`);

        cy.get('.cvat-task-job-list .cvat-job-item').should('have.length', 1);
        cy.get('.cvat-task-job-list').contains('a', `Job #${second}`).click();
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2');
        cy.get(filterButton).click();
        cy.get(builder).within(() => {
            cy.contains('.ant-select-selector', 'Task ID').should('be.visible');
            cy.contains('.ant-select-selector', 'Parent ID').should('be.visible');
            cy.contains('button', 'Apply').click();
        });
        cy.get(queue).find(previousLink).focus();
        cy.contains('.ant-tooltip', `${projectName} / ${projectTaskName} / Job #${first}`).should('be.visible');
        cy.get(queue).find(previousLink).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        cy.get(breadcrumb).contains('a', projectTaskName).click();
        cy.location('search').should('equal', '');
        cy.get('.cvat-task-job-list .cvat-job-item').should('have.length', 2);
    });

    it('uses the current task and descending job IDs after opening a sorted, filtered Jobs list item', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        const filter = JSON.stringify({ '==': [{ var: 'id' }, first] });
        const search = new URLSearchParams({
            filter, sort: 'id', page: '1', pageSize: '12',
        });
        cy.visit(`/jobs?${search}`);

        cy.get('.cvat-job-page-list-item-id').should('have.length', 1);
        cy.contains('.cvat-job-page-list-item-id', `ID: ${first}`).click();
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        cy.get(queue).find(nextLink).realHover();
        cy.contains('.ant-tooltip', `${projectName} / ${projectTaskName} / Job #${second}`).should('be.visible');

        let releaseResponse;
        cy.intercept({
            method: 'GET', pathname: '/api/jobs', query: { sort: 'id', page_size: '2' }, times: 1,
        }, (request) => {
            request.continue(() => new Cypress.Promise((resolve) => { releaseResponse = resolve; }));
        }).as('jobQueue');
        cy.get(queue).find(nextLink).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
        cy.wrap(null).should(() => expect(releaseResponse).to.be.a('function'));
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2').and('have.attr', 'aria-busy', 'true');
        cy.get(queue).find('button[aria-label="Previous job"]').should('be.disabled');
        cy.then(() => releaseResponse());
        cy.wait('@jobQueue');
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2').and('have.attr', 'aria-busy', 'false');
        cy.get(queue).find(previousLink).focus();
        cy.contains('.ant-tooltip', `${projectName} / ${projectTaskName} / Job #${first}`).should('be.visible');
        cy.get(queue).find(previousLink).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        cy.browseWorkspace('Jobs');
        cy.location('search').should('equal', '');
    });

    it('applies a new sort order from the separate job sorting popup', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        const start = `/tasks/${taskId}/jobs/${first}`;
        visitJobDirectly(start);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');

        const sortButton = `${queue} button[aria-label="Sort jobs"]`;
        const sortPopup = '.cvat-job-navigation-sorting';
        const sortDirection = `${sortPopup} button.cvat-switch-sort-order-button:not([disabled])`;
        const nextPath = `${projectName} / ${projectTaskName} / Job #${second}`;
        cy.get(queue).find(nextLink).focus();
        cy.contains('.ant-tooltip', nextPath).should('be.visible');
        cy.get(filterButton).click();
        cy.get(filterButton).should('have.attr', 'aria-expanded', 'true');
        cy.contains('.ant-tooltip', nextPath).should('not.exist');
        cy.get(sortButton).click();
        cy.get(filterButton).should('have.attr', 'aria-expanded', 'false');
        cy.contains('.ant-popover-title', 'ID ↑').should('be.visible');
        cy.get(sortDirection).click();
        cy.contains('.ant-popover-title', 'ID ↓').should('be.visible');
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');

        cy.get(filterButton).click();
        cy.get(sortButton).should('have.attr', 'aria-expanded', 'false');
        cy.get(sortButton).click();
        cy.contains('.ant-popover-title', 'ID ↑').should('be.visible');
        cy.get(sortDirection).click();
        cy.contains('.ant-popover-title', 'ID ↓').should('be.visible');
        cy.get(sortPopup).contains('button', 'Apply').click();
        cy.location('pathname').should('equal', start);
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2');
        cy.get(queue).find(firstJob).should('have.attr', 'href', `/tasks/${taskId}/jobs/${second}`);
        cy.get(queue).find(lastJob).should('be.disabled');
        cy.get(queue).find(previousLink).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
    });

    it('keeps the first bound of a job range while the second bound is being edited', () => {
        const { taskId, jobIds: [jobId] } = resources.projectTask;
        const lower = String(taskId + 1);
        const upper = String(taskId + 2);
        const bounds = `${builder} input[role="spinbutton"]`;
        visitJobDirectly(`/tasks/${taskId}/jobs/${jobId}`);
        cy.get(filterButton).click();
        cy.get(builder).contains('.ant-select-selector', '==').click();
        cy.get('.ant-select-dropdown:visible').contains('.ant-select-item-option-content', 'Between').click();

        cy.get(bounds).first().type(`{selectall}{backspace}${lower}`);
        cy.get(bounds).last().focus();
        cy.get(bounds).first().should('have.value', lower);
        cy.get(builder).contains('button', 'Apply').should('be.disabled');
        cy.get(bounds).last().type(`{selectall}{backspace}${upper}`);
        cy.get(bounds).last().blur();
        cy.get(builder).contains('button', 'Apply').should('be.enabled').click();

        cy.get(filterButton).click();
        cy.get(bounds).first().should('have.value', lower);
        cy.get(bounds).last().should('have.value', upper);
    });

    it('uses the applied filter to move between jobs in different tasks', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        const start = `/tasks/${resources.standaloneTask.taskId}/jobs/${resources.standaloneTask.jobIds[0]}`;
        visitJobDirectly(start);

        cy.get(queue).find('[role="status"]').should('contain.text', 'of 2');
        cy.get(filterButton).click();
        cy.get(builder).contains('.ant-select-selector', 'Task ID').click();
        cy.get('.ant-select-dropdown').not('.ant-select-dropdown-hidden')
            .contains('.ant-select-item-option-content', /^Project ID$/).click();
        const filterInput = `${builder} input[placeholder="Enter number"]`;
        cy.get(filterInput).clear();
        cy.get(filterInput).type(String(resources.projectId));
        cy.get(queue).find('[role="status"]').should('contain.text', 'of 2');
        cy.get(builder).contains('button', 'Apply').click();

        cy.location('pathname').should('equal', start);
        cy.get(queue).find('[role="status"]').should('have.text', '2 matches');
        cy.get(queue).find('button[aria-label="Previous job"]').should('be.disabled');
        cy.get(queue).find(nextLink).should('have.attr', 'href', `/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find(nextLink).focus();
        cy.contains('.ant-tooltip', 'Open first matching job')
            .should('be.visible').and('contain.text', `${projectName} / ${projectTaskName} / Job #${first}`);
        cy.get(queue).find(nextLink).click();

        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        cy.get(queue).find(nextLink).click();

        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2');
        cy.get(queue).find('button[aria-label="Next job"]').should('be.disabled');
        cy.get(queue).find(previousLink).should('have.attr', 'href', `/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find(previousLink).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${first}`);

        cy.get(filterButton).click();
        cy.get(builder).contains('button', 'Reset').click();
        cy.get(builder).contains('.ant-select-selector', 'Task ID').should('be.visible');
        cy.get(builder).find('input[placeholder="Enter number"]').should('have.value', String(taskId));
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
    });

    it('distinguishes a single match outside the current job from being on that match', () => {
        const { taskId, jobIds: [first, second] } = resources.projectTask;
        visitJobDirectly(`/tasks/${taskId}/jobs/${first}`);
        cy.get(filterButton).click();
        cy.get(builder).contains('.ant-select-selector', 'Task ID').click();
        cy.get('.ant-select-dropdown:visible').contains('.ant-select-item-option-content', /^ID$/).click();
        cy.get(builder).find('input[role="spinbutton"]').type(`{selectall}{backspace}${second}`);
        cy.get(builder).contains('button', 'Apply').click();

        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1 match');
        cy.get(queue).find('button[aria-label="Previous job"]').should('be.disabled');
        cy.get(queue).find(nextLink).focus();
        cy.contains('.ant-tooltip', 'Open matching job').should('be.visible').and('contain.text', `Job #${second}`);
        cy.get(queue).find(nextLink).click();

        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1/1');
        cy.get(queue).find(firstJob).should('be.disabled');
        cy.get(queue).find(lastJob).should('be.disabled');
        cy.get(queue).find('button[aria-label="Previous job"]').should('be.disabled');
        cy.get(queue).find('button[aria-label="Next job"]').should('be.disabled');
    });

    it('dismisses the resume prompt when leaving a job', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first] = jobIdsInDefaultOrder(jobIds);
        visitJobDirectly(`/tasks/${taskId}/jobs/${first}`);
        cy.goCheckFrameNumber(3);
        cy.get(queue).find(nextLink).click();
        cy.checkFrameNum(0);
        cy.get(queue).find(previousLink).click();
        cy.get('.cvat-notification-continue-job').should('be.visible');
        cy.get(queue).find(nextLink).click();
        cy.checkFrameNum(0);
        cy.get('.cvat-notification-continue-job').should('not.exist');
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    it('keeps the active job when a state update finishes after switching jobs', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        let releaseUpdate;
        visitJobDirectly(`/tasks/${taskId}/jobs/${first}`);
        cy.get(nextLink).should('be.visible');
        cy.intercept({ method: 'PATCH', pathname: `/api/jobs/${first}`, times: 1 }, (request) => {
            request.continue(() => new Cypress.Promise((resolve) => { releaseUpdate = resolve; }));
        }).as('updateFirst');

        cy.updateJobStateOnAnnotationView('in progress');
        cy.wrap(null).should(() => expect(releaseUpdate).to.be.a('function'));
        cy.get(nextLink).click();
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2').and('have.attr', 'aria-busy', 'false');
        cy.then(() => releaseUpdate());
        cy.wait('@updateFirst').its('response.statusCode').should('equal', 200);
        cy.contains('Job state updated').should('not.exist');
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
        cy.get(breadcrumb).find('[aria-current="page"]').should('have.text', `Job #${second}`);
        cy.get(previousLink).should('have.attr', 'href', `/tasks/${taskId}/jobs/${first}`);
        cy.intercept('PATCH', `/api/jobs/${second}`).as('updateSecond');
        cy.updateJobStateOnAnnotationView('in progress');
        cy.wait('@updateSecond').its('response.body.id').should('equal', second);
        cy.headlessUpdateJob(first, { state: 'new' });
        cy.headlessUpdateJob(second, { state: 'new' });
    });

    it('ignores a delayed job response after navigating back', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        let releaseResponse;
        visitJobDirectly(`/tasks/${taskId}/jobs/${first}`);
        cy.get(breadcrumb).find('[aria-current="page"]').should('have.text', `Job #${first}`);

        cy.intercept({ method: 'GET', pathname: `/api/jobs/${second}`, times: 1 }, (request) => {
            request.continue(() => new Cypress.Promise((resolve) => { releaseResponse = resolve; }));
        }).as('delayedJob');
        cy.get(nextLink).click();
        cy.wrap(null).should(() => expect(releaseResponse).to.be.a('function'));

        cy.window().then((win) => win.history.back());
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${first}`);
        cy.get(breadcrumb).find('[aria-current="page"]').should('have.text', `Job #${first}`);

        cy.then(() => releaseResponse());
        cy.wait('@delayedJob').its('response.statusCode').should('equal', 200);
        cy.get(breadcrumb).find('[aria-current="page"]').should('have.text', `Job #${first}`);
    });

    it('shows the job error when a job disappears from the queue', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        visitJobDirectly(`/tasks/${taskId}/jobs/${first}`);
        cy.intercept({ method: 'GET', pathname: `/api/jobs/${second}` }, {
            statusCode: 404,
            body: { detail: 'Not found.' },
        }).as('missingJob');

        cy.get(nextLink).click();
        cy.wait('@missingJob');
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
        cy.contains('.cvat-not-found', 'Sorry, but this job was not found').should('be.visible');
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    it('refreshes job details and matches immediately after a job leaves the active filter', () => {
        const { taskId, jobIds } = resources.standaloneTask;
        const [first, second] = jobIdsInDefaultOrder(jobIds);
        const option = '.ant-select-dropdown:visible .ant-select-item-option-content';
        visitJobDirectly(`/tasks/${taskId}/jobs/${first}`);
        cy.get(filterButton).click();
        cy.get(builder).contains('button', 'Add rule').click();
        cy.get(builder).find('.rule').last().find('.ant-select-selector').first().click();
        cy.contains(option, /^State$/).click();
        cy.get(builder).find('.rule').last().find('.ant-select-selector').last().click();
        cy.contains(option, /^new$/).click();
        cy.get(builder).contains('button', 'Apply').click();
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2').and('have.attr', 'aria-busy', 'false');

        cy.updateJobStateOnAnnotationView('in progress');
        cy.get(queue).find('[role="status"]').should('have.text', '1 match');
        cy.get(nextLink).should('have.attr', 'href', `/tasks/${taskId}/jobs/${second}`);
        cy.get(breadcrumb).find('[aria-current="page"]').focus();
        cy.contains('.cvat-resource-breadcrumb-tooltip', 'annotation / in progress').should('be.visible');
        cy.updateJobStateOnAnnotationView('new');
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
    });

    it('prompts before leaving a job with unsaved changes using a job arrow or breadcrumb', () => {
        const { taskId, jobIds } = resources.standaloneTask;
        const [jobId] = jobIdsInDefaultOrder(jobIds);
        const jobPath = `/tasks/${taskId}/jobs/${jobId}`;
        visitJobDirectly(jobPath);
        cy.get(nextLink).should('be.visible');
        cy.clickDeleteFrameAnnotationView();
        cy.window().then((win) => {
            cy.stub(win, 'confirm').returns(false).as('confirmLeave');
        });

        cy.get(nextLink).click();

        cy.get('@confirmLeave').should(
            'have.been.calledOnceWithExactly',
            'You have unsaved changes, please confirm leaving this page.',
        );
        cy.location('pathname').should('equal', jobPath);

        cy.get('@confirmLeave').then((confirmLeave) => {
            confirmLeave.returns(true);
        });
        cy.get(breadcrumb).contains('a', standaloneTaskName).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}`);
    });
});
