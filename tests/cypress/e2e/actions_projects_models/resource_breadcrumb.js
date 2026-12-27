// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

context('Resource breadcrumb navigation', () => {
    const runId = Date.now();
    const projectName = `Breadcrumb navigation project ${runId}`;
    const projectTaskName = `Breadcrumb navigation project task ${runId}`;
    const standaloneTaskName = `Breadcrumb navigation standalone task ${runId}`;
    const label = { name: 'Object', attributes: [], type: 'any' };
    const breadcrumb = '.cvat-header nav[aria-label="Breadcrumb"]';
    const pageTitle = '.cvat-resource-details-heading h1';
    const projectHeading = '.cvat-project-details h4.cvat-project-name';
    const browseButton = '.cvat-header button[aria-label="Browse"]';
    const queue = '[aria-label="Job navigation"]';
    const previousLink = 'a[aria-label="Previous job"]';
    const nextLink = 'a[aria-label="Next job"]';
    let projectId;
    let projectTask;
    let standaloneTask;

    function createTask(taskSpec) {
        return cy.readFile('mounted_file_share/images/image_1.jpg', null).then((image) => cy.window().then((win) => (
            cy.headlessCreateTask({ ...taskSpec, segment_size: 2 }, {
                client_files: Array.from({ length: 4 }, (_, index) => {
                    const number = String(index + 1).padStart(3, '0');
                    return new win.File([image], `frame-${number}.jpg`, { type: 'image/jpeg' });
                }),
                image_quality: 70,
                use_cache: true,
                use_zip_chunks: true,
            })
        )));
    }

    before(() => {
        cy.prepareUserSession();
        cy.headlessCreateProject({ name: projectName, labels: [label] }).then((project) => {
            projectId = project.projectId;
            createTask({ name: projectTaskName, project_id: projectId }).then((task) => {
                projectTask = task;
            });
        });
        createTask({ name: standaloneTaskName, labels: [label] }).then((task) => {
            standaloneTask = task;
        });
    });

    after(() => {
        if (projectId) cy.headlessDeleteProject(projectId);
        if (standaloneTask) cy.headlessDeleteTask(standaloneTask.taskId);
    });

    it('shows resource IDs and links to the task and project from a direct job link', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        cy.visit(`/tasks/${taskId}/jobs/${jobId}`);

        cy.get(browseButton).should('be.visible').find('.anticon-compass').should('be.visible');
        cy.get(breadcrumb).within(() => {
            cy.get('.ant-breadcrumb-separator').should('have.text', '//');
            cy.contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
            cy.contains('a', projectName).should('have.attr', 'href', `/projects/${projectId}`)
                .and('have.text', projectName);
            cy.contains('a', projectTaskName).should('have.text', projectTaskName).focus();
        });
        cy.contains('.ant-tooltip', `Task #${taskId} · ${projectTaskName}`).should('be.visible');
        cy.realPress('Enter');

        cy.location('pathname').should('equal', `/tasks/${taskId}`);
        cy.get(breadcrumb).within(() => {
            cy.contains('[aria-current="page"]', projectTaskName).should('be.visible');
            cy.get('.ant-breadcrumb-separator').should('have.text', '/');
            cy.contains('a', projectName).click();
        });
        cy.location('pathname').should('equal', `/projects/${projectId}`);
        cy.contains(projectHeading, projectName).should('be.visible');
        cy.get(breadcrumb).should('not.exist');
        cy.get('.cvat-header-projects-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
        cy.browseWorkspace('Projects');
        cy.location('pathname').should('equal', '/projects');
        cy.get(breadcrumb).should('not.exist');
    });

    it('shows workspace links without a breadcrumb on a standalone task', () => {
        cy.visit(`/tasks/${standaloneTask.taskId}`);

        cy.contains('.cvat-task-details-task-name h4', standaloneTaskName).should('be.visible');
        cy.get(breadcrumb).should('not.exist');
        cy.get('.cvat-header-tasks-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
    });

    it('starts with the default job queue when opening a filtered task job list item', () => {
        const { taskId, jobIds } = projectTask;
        const [first, second] = [...jobIds].sort((a, b) => a - b);
        const filter = JSON.stringify({ '==': [{ var: 'id' }, second] });
        const search = new URLSearchParams({ sort: '-id', filter });
        cy.visit(`/tasks/${taskId}?${search}`);

        cy.get('.cvat-task-job-list .cvat-job-item').should('have.length', 1);
        cy.get('.cvat-task-job-list').contains('a', `Job #${second}`).click();
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2');
        cy.get(queue).find('button[aria-label="Filter jobs"]').click();
        cy.get('.cvat-resource-page-filters-builder').within(() => {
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
        cy.location('search').should((value) => {
            const params = new URLSearchParams(value);
            expect(params.get('sort')).to.equal('-id');
            expect(params.get('filter')).to.equal(filter);
        });
    });

    it('uses the current task and ascending job IDs after opening a sorted, filtered Jobs list item', () => {
        const { taskId, jobIds } = projectTask;
        const [first, second] = [...jobIds].sort((a, b) => a - b);
        const filter = JSON.stringify({ '==': [{ var: 'id' }, first] });
        const search = new URLSearchParams({
            filter, sort: '-id', page: '1', pageSize: '12',
        });
        cy.visit(`/jobs?${search}`);

        cy.get('.cvat-job-page-list-item-id').should('have.length', 1);
        cy.contains('.cvat-job-page-list-item-id', `ID: ${first}`).click();
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        cy.get(queue).find(nextLink).realHover();
        cy.contains('.ant-tooltip', `${projectName} / ${projectTaskName} / Job #${second}`).should('be.visible');

        let releaseResponse;
        cy.intercept({
            method: 'GET', pathname: '/api/jobs', query: { sort: '-id', page_size: '2' }, times: 1,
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
        cy.realPress('Enter');
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
        cy.browseWorkspace('Jobs');
        cy.location('search').should('equal', `?${search}`);
    });

    it('keeps the Jobs sort control in sync with browser history', () => {
        const sortButton = '.cvat-switch-sort-constructor-button';
        const direction = '.cvat-switch-sort-order-button:enabled';
        cy.visit('/jobs?sort=-id&page=1&pageSize=12');
        cy.get(sortButton).click();
        cy.get(direction).click();
        cy.location('search').should('include', 'sort=id');
        cy.get(direction).find('[aria-label="sort-ascending"]').should('be.visible');
        cy.get(sortButton).click();

        cy.go('back');
        cy.location('search').should('include', 'sort=-id');
        cy.get(sortButton).click();
        cy.get(direction).find('[aria-label="sort-descending"]').should('be.visible');
    });

    it('applies a new sort order from the separate job sorting popup', () => {
        const { taskId, jobIds } = projectTask;
        const [first, second] = [...jobIds].sort((a, b) => a - b);
        const start = `/tasks/${taskId}/jobs/${first}`;
        cy.visit(start);
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');

        const filterButton = `${queue} button[aria-label="Filter jobs"]`;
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
        cy.contains('.ant-popover-title', 'ID ↓').should('be.visible');
        cy.get(sortDirection).click();
        cy.contains('.ant-popover-title', 'ID ↑').should('be.visible');
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');

        cy.get(filterButton).click();
        cy.get(sortButton).should('have.attr', 'aria-expanded', 'false');
        cy.get(sortButton).click();
        cy.contains('.ant-popover-title', 'ID ↓').should('be.visible');
        cy.get(sortDirection).click();
        cy.contains('.ant-popover-title', 'ID ↑').should('be.visible');
        cy.get(sortPopup).contains('button', 'Apply').click();
        cy.location('pathname').should('equal', start);
        cy.get(queue).find('[role="status"]').should('have.text', '2 of 2');
        cy.get(queue).find(previousLink).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
    });

    it('keeps the first bound of a job range while the second bound is being edited', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        const lower = String(taskId + 1);
        const upper = String(taskId + 2);
        const filterButton = `${queue} button[aria-label="Filter jobs"]`;
        const builder = '.cvat-resource-page-filters-builder';
        const bounds = `${builder} input[role="spinbutton"]`;
        cy.visit(`/tasks/${taskId}/jobs/${jobId}`);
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
        const { taskId, jobIds } = projectTask;
        const [first, second] = [...jobIds].sort((a, b) => a - b);
        const start = `/tasks/${standaloneTask.taskId}/jobs/${standaloneTask.jobIds[0]}`;
        cy.visit(start);

        cy.get(queue).find('[role="status"]').should('contain.text', 'of 2');
        cy.get(queue).find('button[aria-label="Filter jobs"]').click();
        const builder = '.cvat-resource-page-filters-builder';
        cy.get(builder).contains('.ant-select-selector', 'Task ID').click();
        cy.get('.ant-select-dropdown').not('.ant-select-dropdown-hidden')
            .contains('.ant-select-item-option-content', /^Project ID$/).click();
        const filterInput = `${builder} input[placeholder="Enter number"]`;
        cy.get(filterInput).clear();
        cy.get(filterInput).type(String(projectId));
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

        cy.get(queue).find('button[aria-label="Filter jobs"]').click();
        cy.get(builder).contains('button', 'Reset').click();
        cy.get(builder).contains('.ant-select-selector', 'Task ID').should('be.visible');
        cy.get(builder).find('input[placeholder="Enter number"]').should('have.value', String(taskId));
        cy.get(queue).find('[role="status"]').should('have.text', '1 of 2');
    });

    it('distinguishes a single match outside the current job from being on that match', () => {
        const { taskId, jobIds: [first, second] } = projectTask;
        const builder = '.cvat-resource-page-filters-builder';
        cy.visit(`/tasks/${taskId}/jobs/${first}`);
        cy.get(queue).find('button[aria-label="Filter jobs"]').click();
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
        cy.get(queue).find('button[aria-label="Previous job"]').should('be.disabled');
        cy.get(queue).find('button[aria-label="Next job"]').should('be.disabled');
    });

    it('dismisses the resume prompt when leaving a job', () => {
        const { taskId, jobIds } = projectTask;
        const first = Math.min(...jobIds);
        cy.visit(`/tasks/${taskId}/jobs/${first}`);
        cy.goCheckFrameNumber(1);
        cy.get(queue).find(nextLink).click();
        cy.checkFrameNum(2);
        cy.get(queue).find(previousLink).click();
        cy.get('.cvat-notification-continue-job').should('be.visible');
        cy.get(queue).find(nextLink).click();
        cy.checkFrameNum(2);
        cy.get('.cvat-notification-continue-job').should('not.exist');
    });

    it('ignores a delayed job response after navigating back', () => {
        const { taskId, jobIds } = projectTask;
        const [first, second] = [...jobIds].sort((a, b) => a - b);
        let releaseResponse;
        cy.visit(`/tasks/${taskId}/jobs/${first}`);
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
        const { taskId, jobIds } = projectTask;
        const [first, second] = [...jobIds].sort((a, b) => a - b);
        cy.visit(`/tasks/${taskId}/jobs/${first}`);
        cy.intercept({ method: 'GET', pathname: `/api/jobs/${second}` }, {
            statusCode: 404,
            body: { detail: 'Not found.' },
        }).as('missingJob');

        cy.get(nextLink).click();
        cy.wait('@missingJob');
        cy.location('pathname').should('equal', `/tasks/${taskId}/jobs/${second}`);
        cy.contains('.cvat-not-found', 'Sorry, but this job was not found').should('be.visible');
    });

    it('shares recent task filters between Tasks and a project without applying them automatically', () => {
        const filter = JSON.stringify({ '==': [{ var: 'id' }, projectTask.taskId] });
        const oldFilter = JSON.stringify({ '==': [{ var: 'subset' }, 'validation'] });
        cy.visit(`/tasks?filter=${encodeURIComponent(filter)}`, {
            onBeforeLoad: (win) => {
                win.localStorage.removeItem('recentlyAppliedTasksFilters');
                win.localStorage.setItem('recentlyAppliedProjectTasksFilters', JSON.stringify([oldFilter]));
            },
        });
        cy.get('.cvat-switch-filters-constructor-button').click();
        cy.get('.cvat-resource-page-filters-builder').contains('button', 'Apply').click();
        cy.visit(`/projects/${projectId}`);
        cy.get('.cvat-project-page-tasks-bar .cvat-switch-filters-constructor-button').click();
        cy.get('.cvat-recent-filters-button').click();
        cy.location('search').should((search) => expect(new URLSearchParams(search).has('filter')).to.equal(false));
        const recent = '.cvat-resource-page-recent-filters-list [role="menuitem"]';
        cy.get(recent).should('have.length', 2);
        cy.contains(recent, 'validation').should('be.visible');
        cy.contains(recent, String(projectTask.taskId)).click();
        cy.location('search').should((search) => {
            expect(new URLSearchParams(search).get('filter')).to.include(String(projectTask.taskId));
        });
    });

    it('shows only compatible recent filters on a task job list', () => {
        const compatibleFilter = JSON.stringify({ '==': [{ var: 'state' }, 'new'] });
        const projectFilter = JSON.stringify({
            and: [
                { '==': [{ var: 'project_id' }, projectId] },
                { '==': [{ var: 'state' }, 'completed'] },
            ],
        });
        cy.visit(`/tasks/${standaloneTask.taskId}`, {
            onBeforeLoad: (win) => {
                win.localStorage.setItem('recentlyAppliedJobsFilters', JSON.stringify([
                    'invalid filter', projectFilter, compatibleFilter,
                ]));
            },
        });

        cy.get('.cvat-jobs-list-filters-wrapper').contains('button', /^Filter$/).click();
        cy.get('.cvat-resource-page-filters-builder').contains('button', 'Recent').click();
        cy.get('.cvat-resource-page-recent-filters-list [role="menuitem"]')
            .should('have.length', 1).and('contain.text', 'new').click();
        cy.location('search').should((search) => {
            expect(new URLSearchParams(search).get('filter')).to.equal(compatibleFilter);
        });
    });

    it('aligns the workspace compass with the breadcrumb when opening a job', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        cy.visit(`/tasks/${taskId}`);
        cy.contains('a', `Job #${jobId}`).click();

        cy.get(breadcrumb).contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
        cy.get('.cvat-header').should(([header]) => {
            const nav = header.querySelector('nav[aria-label="Main navigation"]').getBoundingClientRect();
            const trail = header.querySelector('nav[aria-label="Breadcrumb"]').getBoundingClientRect();
            expect(trail.left).to.be.at.least(nav.right);
            expect((trail.top + trail.bottom) / 2).to.be.closeTo((nav.top + nav.bottom) / 2, 1);
        });
    });

    it('offers workspace links from the task header', () => {
        cy.visit(`/tasks/${projectTask.taskId}`);

        cy.get(browseButton).click();
        cy.get('.cvat-workspace-browse-menu a').should(($links) => {
            expect($links.toArray().map((link) => link.textContent)).to.include.members([
                'Projects', 'Tasks', 'Jobs', 'Cloud Storages', 'Requests', 'Models',
            ]);
        });
    });

    it('keeps the task breadcrumb in sync when renaming the task', () => {
        const { taskId } = projectTask;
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
        cy.visit(`/projects/${projectId}`);
        cy.get('.cvat-header-projects-button').should('be.visible');
        cy.contains(projectHeading, projectName).should('be.visible');
        cy.intercept('PATCH', `/api/projects/${projectId}`).as('renameProject');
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

    // https://github.com/cvat-ai/cvat/issues/5119
    it('restores a project task list from its breadcrumb and project card', () => {
        const projectPath = `/projects/${projectId}`;
        const search = `?${new URLSearchParams({
            search: projectTaskName, sort: 'name', page: '1', pageSize: '20',
        })}`;
        cy.visit(`${projectPath}${search}`);
        cy.contains('.cvat-item-task-name', projectTaskName).should('be.visible');

        cy.get('.cvat-item-open-task-button').click();
        cy.get(breadcrumb).contains('a', projectName)
            .should('have.attr', 'href', `${projectPath}${search}`).click();

        cy.location('pathname').should('equal', projectPath);
        cy.contains('.cvat-item-task-name', projectTaskName).should('be.visible');
        cy.location('search').should('equal', search);

        cy.browseWorkspace('Projects');
        cy.contains('.cvat-projects-project-item-card', projectName).click();

        cy.location('pathname').should('equal', projectPath);
        cy.contains('.cvat-item-task-name', projectTaskName).should('be.visible');
        cy.location('search').should('equal', search);
    });

    it('restores the jobs list query from the header', () => {
        const search = '?sort=-id&page=1&pageSize=24';
        cy.visit(`/jobs${search}`);
        cy.get('.cvat-jobs-page-pagination').should('be.visible');

        cy.browseWorkspace('Tasks');
        cy.location('pathname').should('equal', '/tasks');
        cy.get(browseButton).should('not.exist');
        cy.get('.cvat-header-tasks-button').should('have.attr', 'aria-current', 'page');
        cy.get('.cvat-header-jobs-button').should('have.attr', 'href', `/jobs${search}`).click();

        cy.location('pathname').should('equal', '/jobs');
        cy.location('search').should('equal', search);
        cy.get('.cvat-header-jobs-button').should('have.attr', 'aria-current', 'page');
    });

    it('clears the active Tasks search when clicking the CVAT logo on Tasks', () => {
        const search = '.cvat-tasks-page-search-bar input';
        cy.visit(`/tasks?search=${encodeURIComponent(projectTaskName)}`);
        cy.get(search).should('have.value', projectTaskName);
        cy.get('.cvat-item-task-name').should('have.length', 1).and('contain.text', projectTaskName);
        cy.get('.cvat-header-brand').click();
        cy.location('search').should('equal', '');
        cy.get(search).should('have.value', '');
        cy.get('.cvat-item-task-name').should('have.length.greaterThan', 1);

        cy.go('back');
        cy.get(search).should('have.value', projectTaskName);
        cy.get('.cvat-item-task-name').should('have.length', 1).and('contain.text', projectTaskName);
    });

    it('opens the filtered Tasks list from Browse with the keyboard', () => {
        const { jobIds: [jobId] } = projectTask;
        const search = `?search=${encodeURIComponent(projectTaskName)}`;
        cy.visit(`/tasks${search}`);
        cy.get('.cvat-item-open-task-button').click();

        cy.contains('a', `Job #${jobId}`).click();
        cy.get(breadcrumb).contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
        cy.get('.cvat-header-projects-button').should('not.exist');
        cy.get(browseButton).focus();
        cy.realPress('Enter');
        cy.get('[role="menu"]').contains('[role="menuitem"]', /^Tasks$/).focus();
        cy.realPress('Enter');

        cy.location('pathname').should('equal', '/tasks');
        cy.location('search').should((value) => {
            expect(new URLSearchParams(value).get('search')).to.equal(projectTaskName);
        });
        cy.get('.cvat-header-tasks-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
    });

    it('restores the task job list query through the breadcrumb', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        const taskPath = `/tasks/${taskId}`;
        const search = '?sort=id&page=1&pageSize=10';
        cy.visit(`${taskPath}${search}`);
        cy.contains('a', `Job #${jobId}`).click();

        cy.get(breadcrumb).contains('a', projectTaskName).should('have.attr', 'href', `${taskPath}${search}`).click();
        cy.location('pathname').should('equal', taskPath);
        cy.location('search').should('equal', search);
    });

    [
        ['analytics', 'Analytics'],
        ['quality-control', 'Quality control'],
        ['consensus', 'Consensus management'],
        ['guide', 'Annotation guide'],
        ['jobs/create', 'Add a new job'],
    ].forEach(([path, title]) => {
        it(`shows the parent task in the ${title} breadcrumb`, () => {
            const taskPath = `/tasks/${projectTask.taskId}`;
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
        const { taskId, jobIds: [jobId] } = projectTask;
        const jobPath = `/tasks/${taskId}/jobs/${jobId}`;
        cy.visit(`${jobPath}/analytics`);
        cy.get(breadcrumb).within(() => {
            cy.get('.ant-breadcrumb-separator').should('have.text', '///');
            cy.contains('[aria-current="page"]', 'Analytics').should('be.visible');
            cy.contains('a', projectName).should('have.attr', 'href', `/projects/${projectId}`);
            cy.contains('a', projectTaskName).should('have.attr', 'href', `/tasks/${taskId}`);
            cy.contains('a', `Job #${jobId}`).should('have.attr', 'href', jobPath);
        });
        cy.contains(pageTitle, 'Analytics').should('be.visible');
        cy.get('.cvat-analytics-inner').contains('button', 'Export events').should('be.visible');
    });

    it('prompts before leaving a job with unsaved changes using a job arrow or breadcrumb', () => {
        const { taskId, jobIds } = standaloneTask;
        const jobId = Math.min(...jobIds);
        const jobPath = `/tasks/${taskId}/jobs/${jobId}`;
        cy.visit(jobPath);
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
