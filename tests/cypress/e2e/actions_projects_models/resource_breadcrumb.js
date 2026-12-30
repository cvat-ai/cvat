// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { breadcrumb, browseButton, setupNavigation } from '../../support/navigation';

context('Resource breadcrumbs', () => {
    const resources = setupNavigation();
    const { projectName, projectTaskName, standaloneTaskName } = resources;
    const pageTitle = '.cvat-resource-details-heading h1';
    const projectHeading = '.cvat-project-details h4.cvat-project-name';

    function holdResponse(pathname) {
        let resume;
        cy.intercept({ method: 'GET', pathname, times: 1 }, (request) => {
            request.continue(() => new Cypress.Promise((resolve) => { resume = resolve; }));
        }).as('loadResource');

        return {
            waitUntilPending() {
                cy.wrap(null).should(() => expect(resume).to.be.a('function'));
            },
            release() {
                cy.then(() => resume());
                cy.wait('@loadResource');
            },
        };
    }

    // https://github.com/cvat-ai/cvat/pull/11627#discussion_r5072006298
    it('keeps workspace links visible while opening a project from Projects', () => {
        const { projectId } = resources;
        const projectPath = `/projects/${projectId}`;
        cy.visit(`/projects?search=${encodeURIComponent(projectName)}`);
        cy.contains('.cvat-projects-project-item-title', projectName).should('be.visible');
        const request = holdResponse(`/api${projectPath}`);

        cy.contains('.cvat-projects-project-item-title', projectName).click();
        cy.location('pathname').should('equal', projectPath);
        request.waitUntilPending();
        cy.get('.cvat-header-projects-button').should('be.visible');
        cy.get(browseButton).should('not.exist');

        request.release();
        cy.contains(projectHeading, projectName).should('be.visible');
        cy.get('.cvat-header-projects-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
    });

    it('shows resource IDs and links to the task and project from a direct job link', () => {
        const { taskId, jobIds: [jobId] } = resources.projectTask;
        cy.visit(`/tasks/${taskId}/jobs/${jobId}`);

        cy.get(browseButton).should('be.visible').find('.anticon-compass').should('be.visible');
        cy.get(breadcrumb).within(() => {
            cy.get('.ant-breadcrumb-separator').should('have.text', '//');
            cy.contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
            cy.contains('a', projectName).should('have.attr', 'href', `/projects/${resources.projectId}`)
                .and('have.text', projectName);
            cy.contains('a', projectTaskName).should('have.text', projectTaskName).focus();
        });
        cy.contains('.ant-tooltip', `Task #${taskId} · ${projectTaskName}`).should('be.visible');
        cy.get(breadcrumb).contains('a', projectTaskName).click();

        cy.location('pathname').should('equal', `/tasks/${taskId}`);
        cy.get(breadcrumb).within(() => {
            cy.contains('[aria-current="page"]', projectTaskName).should('be.visible');
            cy.get('.ant-breadcrumb-separator').should('have.text', '/');
            cy.contains('a', projectName).click();
        });
        cy.location('pathname').should('equal', `/projects/${resources.projectId}`);
        cy.contains(projectHeading, projectName).should('be.visible');
        cy.get(breadcrumb).should('not.exist');
        cy.get('.cvat-header-projects-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
        cy.browseWorkspace('Projects');
        cy.location('pathname').should('equal', '/projects');
        cy.get(breadcrumb).should('not.exist');
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    it('keeps the task path visible while opening Quality control from Actions', () => {
        const { taskId } = resources.projectTask;
        cy.openTaskById(taskId);
        const request = holdResponse(`/api/tasks/${taskId}`);

        cy.get('.cvat-task-page-actions-button').click();
        cy.contains('a', 'Quality control').click();
        request.waitUntilPending();
        cy.get(breadcrumb).within(() => {
            cy.contains('a', projectName).should('have.attr', 'href', `/projects/${resources.projectId}`);
            cy.contains('a', projectTaskName).should('have.attr', 'href', `/tasks/${taskId}`);
            cy.contains('[aria-current="page"]', 'Quality control').should('be.visible');
        });

        request.release();
        cy.contains(pageTitle, 'Quality control').should('be.visible');
        cy.get(breadcrumb).find('[aria-current="page"]').should('have.text', 'Quality control');
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    ['job', 'quality-control'].forEach((source) => {
        it(`keeps the project and task visible while returning from ${source}`, () => {
            const { taskId, jobIds: [jobId] } = resources.projectTask;
            const taskPath = `/tasks/${taskId}`;
            const subpath = source === 'job' ? `jobs/${jobId}` : source;
            cy.visit(`${taskPath}/${subpath}`);
            cy.get(breadcrumb).contains('a', projectTaskName).should('be.visible');
            const request = holdResponse(`/api${taskPath}`);

            cy.get(breadcrumb).contains('a', projectTaskName).click();
            request.waitUntilPending();
            cy.get(breadcrumb).within(() => {
                cy.contains('a', projectName).should('have.attr', 'href', `/projects/${resources.projectId}`);
                cy.contains('[aria-current="page"]', projectTaskName).should('be.visible');
                cy.get('.ant-breadcrumb-separator').should('have.length', 1);
            });
            cy.get('[aria-label="Job navigation"]').should('not.exist');

            request.release();
            cy.contains('.cvat-task-details-task-name h4', projectTaskName).should('be.visible');
            cy.get(breadcrumb).find('[aria-current="page"]').should('have.text', projectTaskName);
        });
    });

    it('shows workspace links without a breadcrumb on a standalone task', () => {
        cy.visit(`/tasks/${resources.standaloneTask.taskId}`);

        cy.contains('.cvat-task-details-task-name h4', standaloneTaskName).should('be.visible');
        cy.get(breadcrumb).should('not.exist');
        cy.get('.cvat-header-tasks-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    it('shows workspace links when the parent project is inaccessible', () => {
        const { taskId } = resources.projectTask;
        cy.intercept({ method: 'GET', pathname: `/api/tasks/${taskId}` }, (request) => {
            request.continue((response) => {
                expect(response.body.project_id).to.equal(resources.projectId);
                response.send({ body: { ...response.body, project_name: null } });
            });
        });
        cy.visit(`/tasks/${taskId}`);
        cy.contains('.cvat-task-details-task-name h4', projectTaskName).should('be.visible');
        cy.get('.cvat-header-tasks-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
        cy.get(breadcrumb).should('not.exist');
    });

    // https://github.com/cvat-ai/cvat/pull/11627#discussion_r5072262973
    it('keeps the task path visible while opening a job and aligns it with the compass', () => {
        const { taskId, jobIds: [jobId] } = resources.projectTask;
        cy.visit(`/tasks/${taskId}`);
        const request = holdResponse(`/api/jobs/${jobId}`);
        cy.contains('a', `Job #${jobId}`).click();

        request.waitUntilPending();
        cy.get(breadcrumb).within(() => {
            cy.contains('a', projectName).should('be.visible');
            cy.contains('a', projectTaskName).should('be.visible');
            cy.contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
        });
        cy.get('[aria-label="Job navigation"]').should('not.exist');

        request.release();
        cy.get('[aria-label="Job navigation"]').should('be.visible');
        cy.get(breadcrumb).contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
        cy.get('.cvat-header').should(([header]) => {
            const nav = header.querySelector('nav[aria-label="Main navigation"]').getBoundingClientRect();
            const trail = header.querySelector('nav[aria-label="Breadcrumb"]').getBoundingClientRect();
            expect(trail.left).to.be.at.least(nav.right);
            expect((trail.top + trail.bottom) / 2).to.be.closeTo((nav.top + nav.bottom) / 2, 1);
        });
    });

    // https://github.com/cvat-ai/cvat/pull/11627
    it('shows the destination position and controls while the next job loads', () => {
        const { taskId, jobIds } = resources.projectTask;
        const [first, second] = [...jobIds].sort((a, b) => b - a);
        const queue = '[aria-label="Job navigation"]';
        cy.visit(`/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        const request = holdResponse(`/api/jobs/${second}`);

        cy.get(queue).find('a[aria-label="Next job"]').click();
        request.waitUntilPending();
        cy.get(breadcrumb).contains('[aria-current="page"]', `Job #${second}`).should('be.visible');
        cy.get(queue).within(() => {
            cy.get('[role="status"]').should('have.text', '2 of 2').and('have.attr', 'aria-busy', 'true');
            cy.get('button[aria-label="Previous job"]').should('be.disabled');
            cy.get('button[aria-label="Next job"]').should('be.disabled');
            cy.get('button[aria-label="Sort jobs"]').should('be.visible');
            cy.get('button[aria-label="Filter jobs"]').should('be.visible');
        });

        request.release();
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2').and('have.attr', 'aria-busy', 'false');
        cy.get(queue).find('a[aria-label="Previous job"]').should('have.attr', 'href', `/tasks/${taskId}/jobs/${first}`);
    });

    it('shows workspace links on hover without moving keyboard focus', () => {
        cy.visit(`/tasks/${resources.projectTask.taskId}`);
        cy.get('.cvat-header-brand').focus();

        cy.get(browseButton).realHover();
        cy.get('.cvat-workspace-browse-menu').should('be.visible');
        cy.get('.cvat-header-brand').should('have.focus');
        cy.get('.cvat-workspace-browse-menu a').should(($links) => {
            expect($links.toArray().map((link) => link.textContent)).to.include.members([
                'Projects', 'Tasks', 'Jobs', 'Cloud Storages', 'Requests', 'Models',
            ]);
        });

        cy.get('.cvat-workspace-browse-menu a').first().realHover();
        cy.get('.cvat-header-brand').realHover();
        cy.get('.cvat-workspace-browse-menu:visible').should('not.exist');
    });

    it('keeps the task breadcrumb in sync when renaming the task', () => {
        const { taskId } = resources.projectTask;
        const taskTitle = '.cvat-task-details-task-name';
        cy.visit(`/tasks/${taskId}`);

        cy.get(taskTitle).find('[aria-label="edit"]').click();
        cy.get(taskTitle).find('h4').should('not.exist');
        cy.get(taskTitle).find('textarea').type('{selectall}{backspace}{Enter}');
        cy.get(taskTitle).find('h4').should('have.text', projectTaskName);

        cy.intercept({ method: 'PATCH', pathname: `/api/tasks/${taskId}`, times: 1 }, {
            statusCode: 403,
            body: { detail: 'Task rename was rejected.' },
        }).as('rejectedRename');
        const draft = `${projectTaskName} draft`;
        cy.get(taskTitle).find('[aria-label="edit"]').click();
        cy.get(taskTitle).find('textarea').type(`{selectall}{backspace}${draft}{Enter}`);
        cy.wait('@rejectedRename').its('response.statusCode').should('equal', 403);
        cy.get(taskTitle).find('h4').should('have.text', projectTaskName);
        cy.get(breadcrumb).find('[aria-current="page"] .cvat-resource-breadcrumb-name')
            .should('contain.text', projectTaskName)
            .and('not.contain.text', draft);

        const renamedTask = `${projectTaskName} renamed`;
        cy.renameTask(projectTaskName, renamedTask);
        cy.get(breadcrumb).contains('[aria-current="page"]', renamedTask).should('be.visible');
        cy.renameTask(renamedTask, projectTaskName);
        cy.get(breadcrumb).contains('[aria-current="page"]', projectTaskName).should('be.visible');
    });

    it('renames a project inline from its details card', () => {
        cy.visit(`/projects/${resources.projectId}`);
        cy.get('.cvat-header-projects-button').should('be.visible');
        cy.contains(projectHeading, projectName).should('be.visible');
        cy.intercept('PATCH', `/api/projects/${resources.projectId}`).as('renameProject');
        const renamedProject = `${projectName} renamed`;
        [[projectName, renamedProject], [renamedProject, projectName]].forEach(([name, nextName]) => {
            cy.get(projectHeading).find('[aria-label="edit"]').click();
            cy.get(projectHeading).should('not.exist');
            cy.get('.cvat-project-details .cvat-project-name textarea').should('have.value', name)
                .type(`{selectall}{backspace}${nextName}{Enter}`);
            cy.wait('@renameProject').its('response.body.name').should('equal', nextName);
            cy.get(projectHeading).should('have.text', nextName);
            cy.get(breadcrumb).should('not.exist');
        });
    });

    [
        ['analytics', 'Analytics'],
        ['quality-control', 'Quality control'],
        ['consensus', 'Consensus management'],
        ['guide', 'Annotation guide'],
        ['jobs/create', 'Add a new job'],
    ].forEach(([path, title]) => {
        it(`shows the parent task in the ${title} breadcrumb`, () => {
            const taskPath = `/tasks/${resources.projectTask.taskId}`;
            cy.visit(`${taskPath}/${path}`);

            cy.get(breadcrumb).within(() => {
                cy.get('.ant-breadcrumb-separator').should('have.text', '//');
                cy.contains('[aria-current="page"]', title).should('be.visible');
                cy.contains('a', projectTaskName).should('have.attr', 'href', taskPath);
            });
            cy.contains(pageTitle, title).should('be.visible');
            cy.get('.cvat-back-btn').should('not.exist');
            cy.get(browseButton).should('be.visible');
        });
    });

    it('links to the project, task, and job from job analytics', () => {
        const { taskId, jobIds: [jobId] } = resources.projectTask;
        const jobPath = `/tasks/${taskId}/jobs/${jobId}`;
        cy.visit(`${jobPath}/analytics`);
        cy.get(breadcrumb).within(() => {
            cy.get('.ant-breadcrumb-separator').should('have.text', '///');
            cy.contains('[aria-current="page"]', 'Analytics').should('be.visible');
            cy.contains('a', projectName).should('have.attr', 'href', `/projects/${resources.projectId}`);
            cy.contains('a', projectTaskName).should('have.attr', 'href', `/tasks/${taskId}`);
            cy.contains('a', `Job #${jobId}`).should('have.attr', 'href', jobPath);
        });
        cy.contains(pageTitle, 'Analytics').should('be.visible');
        cy.get('.cvat-analytics-inner').contains('button', 'Export events').should('be.visible');
    });
});
