// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

context('Resource breadcrumb navigation', () => {
    const projectName = 'Breadcrumb navigation project';
    const projectTaskName = 'Breadcrumb navigation project task';
    const standaloneTaskName = 'Breadcrumb navigation standalone task';
    const label = { name: 'Object', attributes: [], type: 'any' };
    const breadcrumb = '.cvat-header nav[aria-label="Breadcrumb"]';
    const pageTitle = '.cvat-resource-details-heading h1';
    const browseButton = '.cvat-header button[aria-label="Browse"]';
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

        cy.get(browseButton).should('be.visible').and('have.text', 'Browse').find('svg').should('have.length', 1);
        cy.get('.cvat-navigation-preview-controls').should('not.exist');
        cy.get(breadcrumb).within(() => {
            cy.get('.ant-breadcrumb-separator').should('have.text', '//');
            cy.contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
            cy.contains('a', projectName).should('have.attr', 'href', `/projects/${projectId}`)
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
        cy.location('pathname').should('equal', `/projects/${projectId}`);
        cy.get(breadcrumb).contains('[aria-current="page"]', projectName).should('be.visible');
        cy.browseWorkspace('Projects');
        cy.location('pathname').should('equal', '/projects');
        cy.get(breadcrumb).should('not.exist');
    });

    it('switches header layouts and restores the selected layout when reopening a job', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        cy.viewport(1500, 900);
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?navigationPreview=below&navigationPreviewToolbar`);

        ['Below', 'Inline', 'Split'].forEach((layout) => {
            cy.contains('[aria-label="Header layout"] label', layout).click();
            cy.get(`.cvat-header-${layout.toLowerCase()}`).within(() => {
                cy.contains('nav[aria-label="Breadcrumb"]', `Job #${jobId}`).should('be.visible');
                cy.get('.cvat-header-jobs-button').should('be.visible');
            });
        });

        cy.contains('[aria-label="Header layout"] label', 'Inline left').click();
        cy.get('.cvat-header-inline-left').should(([header]) => {
            const trail = header.querySelector('.cvat-header-location').getBoundingClientRect();
            const nav = header.querySelector('.cvat-left-header').getBoundingClientRect();
            expect(trail.right).to.be.at.most(nav.left);
            expect(trail.top).to.be.lessThan(nav.bottom);
            expect(trail.bottom).to.be.greaterThan(nav.top);
        });

        cy.get(breadcrumb).contains('a', projectTaskName).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}`);
        cy.get(breadcrumb).contains('[aria-current="page"]', projectTaskName).should('be.visible');
        cy.contains('a', `Job #${jobId}`).click();
        cy.get('.cvat-header-inline-left').contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
    });

    it('keeps the job breadcrumb separator when changing header layouts', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        const separators = `${breadcrumb} .ant-breadcrumb-separator`;
        const toolbar = '[aria-label="Breadcrumb separator"]';
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?navigationPreview=browse&navigationPreviewToolbar`);

        cy.get(separators).should('have.text', '//');
        cy.get(toolbar).find('[title="Chevron"]').click();
        cy.get(separators).find('svg').should('have.length', 2);

        cy.contains('[aria-label="Header layout"] label', 'Split').click();
        cy.get(separators).find('svg').should('have.length', 2);
        cy.get(toolbar).find('[title="Slash"]').click();
        cy.get(separators).should('have.text', '//');
    });

    it('offers the workspace menu on detail pages and renames resources from their cards', () => {
        const { taskId } = projectTask;
        const taskTitle = '.cvat-task-details-task-name';
        cy.visit(`/tasks/${taskId}`);

        cy.get(browseButton).click();
        cy.get('.cvat-workspace-browse-menu a').should(($links) => {
            expect($links.toArray().map((link) => link.textContent)).to.include.members([
                'Projects', 'Tasks', 'Jobs', 'Cloud Storages', 'Requests', 'Models',
            ]);
        });
        cy.contains(taskTitle, projectTaskName).click();
        cy.get('.cvat-task-top-bar').contains('button', 'Actions').should('be.visible');
        cy.get('.cvat-task-details .cvat-task-page-actions-button').should('not.exist');

        cy.get(taskTitle).find('[aria-label="edit"]').click();
        cy.get(taskTitle).find('h4').should('not.exist');
        cy.get(taskTitle).find('textarea').type('{selectall}{backspace}{Enter}');
        cy.get(taskTitle).contains('Enter a name.').should('be.visible');

        cy.intercept({ method: 'PATCH', pathname: `/api/tasks/${taskId}`, times: 1 }, {
            statusCode: 403,
            body: { detail: 'Task rename was rejected.' },
        }).as('rejectedRename');
        const draft = `${projectTaskName} draft`;
        cy.get(taskTitle).find('textarea').type(`${draft}{Enter}`);
        cy.wait('@rejectedRename').its('response.statusCode').should('equal', 403);
        cy.get(taskTitle).find('textarea').should('have.value', draft);
        cy.get(breadcrumb).find('[aria-current="page"] .cvat-resource-breadcrumb-name')
            .should('contain.text', projectTaskName)
            .and('not.contain.text', draft);
        cy.realPress('Escape');
        cy.get(taskTitle).find('textarea').should('not.exist');
        cy.get(taskTitle).find('h4').should('have.text', projectTaskName);

        const renamedTask = `${projectTaskName} renamed`;
        cy.renameTask(projectTaskName, renamedTask);
        cy.get(taskTitle).find('h4').should('have.text', renamedTask);
        cy.renameTask(renamedTask, projectTaskName);
        cy.get(breadcrumb).contains('a', projectName).click();

        cy.get(browseButton).should('be.visible');
        cy.contains(pageTitle, projectName).should('be.visible');
        cy.intercept('PATCH', `/api/projects/${projectId}`).as('renameProject');
        const renamedProject = `${projectName} renamed`;
        [[projectName, renamedProject], [renamedProject, projectName]].forEach(([name, nextName]) => {
            cy.get('button[aria-label="Rename project"]').click();
            cy.get('.cvat-resource-details-name-editor textarea').should('have.value', name)
                .type(`{selectall}{backspace}${nextName}{Enter}`);
            cy.wait('@renameProject').its('response.body.name').should('equal', nextName);
            cy.get(pageTitle).should('have.text', nextName);
        });
    });

    // https://github.com/cvat-ai/cvat/pull/11242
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
        cy.get(browseButton).click();
        cy.contains('.cvat-workspace-browse-menu a', /^Jobs$/).should('have.attr', 'href', `/jobs${search}`).click();

        cy.location('pathname').should('equal', '/jobs');
        cy.location('search').should('equal', search);
    });

    it('opens the filtered Tasks list from Browse with the keyboard', () => {
        const { jobIds: [jobId] } = projectTask;
        const search = `?search=${encodeURIComponent(projectTaskName)}`;
        cy.visit(`/tasks${search}`);
        cy.get('.cvat-item-open-task-button').click();

        cy.contains('a', `Job #${jobId}`).click();
        cy.get(breadcrumb).contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
        cy.get('.cvat-header-projects-button').should('not.be.visible');
        cy.get(browseButton).focus();
        cy.realPress('Enter');
        cy.get('[role="menu"]').contains('[role="menuitem"]', /^Tasks$/).focus();
        cy.realPress('Enter');

        cy.location('pathname').should('equal', '/tasks');
        cy.location('search').should((value) => {
            expect(new URLSearchParams(value).get('search')).to.equal(projectTaskName);
        });
        cy.get(browseButton).should('be.visible');
    });

    it('returns to the task job list with its query and uses Jobs for a direct job link', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        const search = '?sort=id&page=1&pageSize=10';
        cy.visit(`/tasks/${taskId}${search}&navigationPreview=back-to-list`);
        cy.contains('a', `Job #${jobId}`).click();

        cy.contains('.cvat-header a', 'Back to list').should('have.attr', 'href', `/tasks/${taskId}${search}`).click();
        cy.location('pathname').should('equal', `/tasks/${taskId}`);
        cy.location('search').should('equal', search);

        cy.visit(`/tasks/${taskId}/jobs/${jobId}?navigationPreview=back-to-list`);
        cy.contains('.cvat-header a', 'Back to list').should('have.attr', 'href', '/jobs');
    });

    it('opens and collapses the workspace sidebar beside the editor', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        const sidebar = 'nav[aria-label="Workspace navigation"]';
        cy.visit(`/tasks/${taskId}/jobs/${jobId}?navigationPreview=sidebar`);

        cy.get(sidebar).should('not.be.visible');
        cy.get('.cvat-navigation-preview-controls').should('not.exist');
        cy.contains('.cvat-header button', 'Workspace').click();
        cy.contains('.cvat-header button', 'Workspace').should('have.attr', 'aria-expanded', 'true');
        cy.get(sidebar).contains('a', /^Projects$/).should('be.visible');
        cy.get('.cvat-annotation-page').should(([editor]) => {
            const panel = editor.closest('.cvat-app-layout').querySelector(sidebar);
            expect(panel.getBoundingClientRect().right).to.be.at.most(editor.getBoundingClientRect().left);
        });

        cy.contains('.cvat-header button', 'Workspace').click();
        cy.contains('.cvat-header button', 'Workspace').should('have.attr', 'aria-expanded', 'false');
        cy.get(sidebar).should('not.be.visible');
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
            cy.get('.cvat-resource-details-heading .cvat-back-btn').should('not.exist');
            cy.get(browseButton).should('be.visible');
        });
    });

    it('links to the project, task, and job from job analytics', () => {
        const { taskId, jobIds: [jobId] } = projectTask;
        const jobPath = `/tasks/${taskId}/jobs/${jobId}`;
        cy.visit(`${jobPath}/analytics?navigationPreview=split`);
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

    it('prompts before leaving a job with unsaved changes through the breadcrumb', () => {
        const { taskId, jobIds: [jobId] } = standaloneTask;
        const jobPath = `/tasks/${taskId}/jobs/${jobId}`;
        cy.visit(jobPath);
        cy.clickDeleteFrameAnnotationView();
        cy.window().then((win) => {
            cy.stub(win, 'confirm').returns(false).as('confirmLeave');
        });

        cy.get(breadcrumb).contains('a', standaloneTaskName).click();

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
