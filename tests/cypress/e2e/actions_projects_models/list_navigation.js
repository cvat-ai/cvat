// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

import { breadcrumb, browseButton, setupNavigation } from '../../support/navigation';

context('Resource list navigation', () => {
    const resources = setupNavigation();
    const { projectName, projectTaskName } = resources;

    // https://github.com/cvat-ai/cvat/pull/11627#discussion_r5075621268
    it('keeps the open Jobs sort control in sync with browser history without losing focus', () => {
        const sortButton = '.cvat-switch-sort-constructor-button';
        const direction = '.cvat-switch-sort-order-button:enabled';
        cy.visit('/jobs?sort=-id&page=1&pageSize=12');
        cy.get(sortButton).click();
        cy.get(direction).focus();
        cy.get(direction).click();
        cy.location('search').should('include', 'sort=id');
        cy.get(direction).should('have.focus').find('[aria-label="sort-ascending"]').should('be.visible');

        cy.go('back');
        cy.location('search').should('include', 'sort=-id');
        cy.get(direction).find('[aria-label="sort-descending"]').should('be.visible');

        cy.go('forward');
        cy.location('search').should('include', 'sort=id');
        cy.get(direction).find('[aria-label="sort-ascending"]').should('be.visible');
        cy.get(sortButton).click();
    });

    it('shares recent task filters between Tasks and a project without applying them automatically', () => {
        const filter = JSON.stringify({ '==': [{ var: 'id' }, resources.projectTask.taskId] });
        const oldFilter = JSON.stringify({ '==': [{ var: 'subset' }, 'validation'] });
        cy.visit(`/tasks?filter=${encodeURIComponent(filter)}`, {
            onBeforeLoad: (win) => {
                win.localStorage.removeItem('recentlyAppliedTasksFilters');
                win.localStorage.setItem('recentlyAppliedProjectTasksFilters', JSON.stringify([oldFilter]));
            },
        });
        cy.get('.cvat-switch-filters-constructor-button').click();
        cy.get('.cvat-resource-page-filters-builder').contains('button', 'Apply').click();
        cy.visit(`/projects/${resources.projectId}`);
        cy.get('.cvat-project-page-tasks-bar .cvat-switch-filters-constructor-button').click();
        cy.get('.cvat-recent-filters-button').click();
        cy.location('search').should((search) => expect(new URLSearchParams(search).has('filter')).to.equal(false));
        const recent = '.cvat-resource-page-recent-filters-list [role="menuitem"]';
        cy.get(recent).should('have.length', 2);
        cy.contains(recent, 'validation').should('be.visible');
        cy.contains(recent, String(resources.projectTask.taskId)).click();
        cy.location('search').should((search) => {
            expect(new URLSearchParams(search).get('filter')).to.include(String(resources.projectTask.taskId));
        });
    });

    it('shows only compatible recent filters on a task job list', () => {
        const compatibleFilter = JSON.stringify({ '==': [{ var: 'state' }, 'new'] });
        const projectFilter = JSON.stringify({
            and: [
                { '==': [{ var: 'project_id' }, resources.projectId] },
                { '==': [{ var: 'state' }, 'completed'] },
            ],
        });
        cy.visit(`/tasks/${resources.standaloneTask.taskId}`, {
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

    // https://github.com/cvat-ai/cvat/pull/11627
    it('opens the default task list from the project breadcrumb and project card', () => {
        const projectPath = `/projects/${resources.projectId}`;
        const search = new URLSearchParams({
            search: projectTaskName, sort: 'name', page: '1', pageSize: '20',
        });
        const searchInput = '.cvat-project-page-tasks-search-bar input';

        function checkDefaultList() {
            cy.location('pathname').should('equal', projectPath);
            cy.contains('.cvat-item-task-name', projectTaskName).should('be.visible');
            cy.get(searchInput).should('have.value', '');
            cy.location('search').should((value) => {
                const params = new URLSearchParams(value);
                expect(params.has('search')).to.be.false;
                expect(params.has('sort')).to.be.false;
                expect(params.get('pageSize')).to.equal('10');
            });
        }

        cy.visit(`${projectPath}?${search}`);
        cy.get(searchInput).should('have.value', projectTaskName);
        cy.get('.cvat-item-open-task-button').click();
        cy.get(breadcrumb).contains('a', projectName).should('have.attr', 'href', projectPath).click();
        checkDefaultList();

        cy.get(searchInput).type(`${projectTaskName}{enter}`);
        cy.location('search').should('include', 'search=');
        cy.browseWorkspace('Projects');
        cy.contains('.cvat-projects-project-item-card', projectName).click();
        checkDefaultList();
    });

    it('opens Jobs without the previous sort order or pagination from the header', () => {
        cy.visit('/jobs?sort=id&page=1&pageSize=24');
        cy.get('.cvat-jobs-page-pagination').should('be.visible');

        cy.browseWorkspace('Tasks');
        cy.location('pathname').should('equal', '/tasks');
        cy.get(browseButton).should('not.exist');
        cy.get('.cvat-header-tasks-button').should('have.attr', 'aria-current', 'page');
        cy.get('.cvat-header-jobs-button').should('have.attr', 'href', '/jobs').click();

        cy.location('pathname').should('equal', '/jobs');
        cy.location('search').should('equal', '');
        cy.get('.cvat-header-jobs-button').should('have.attr', 'aria-current', 'page');
    });

    [
        ['projects', '.cvat-projects-project-item-title'],
        ['tasks', '.cvat-item-task-name'],
        ['jobs', '.cvat-job-page-list-item-id'],
    ].forEach(([path, item]) => {
        // https://github.com/cvat-ai/cvat/pull/11627#discussion_r5075335342
        it(`keeps focus on search submission and clears the search via the active ${path} link`, () => {
            const search = `missing-${projectName}`;
            const searchInput = `.cvat-${path}-page-search-bar input`;
            cy.visit(`/${path}`);
            cy.get(item).first().should('be.visible');
            cy.get(searchInput).type(search);
            cy.location('search').should((query) => expect(new URLSearchParams(query).has('search')).to.equal(false));
            cy.get(searchInput).type('{enter}');
            cy.location('search').should((query) => expect(new URLSearchParams(query).get('search')).to.equal(search));
            cy.get(`.cvat-empty-${path}-list .ant-empty`).should('be.visible');
            cy.get(searchInput).should('have.value', search).and('have.focus');

            cy.get(`.cvat-header-${path}-button`).click();
            cy.location('search').should('equal', '');
            cy.get(searchInput).should('have.value', '');
            cy.get(item).first().should('be.visible');
        });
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

    it('opens Tasks without a previous search from the Browse menu', () => {
        const { jobIds: [jobId] } = resources.projectTask;
        const search = `?search=${encodeURIComponent(projectTaskName)}`;
        cy.visit(`/tasks${search}`);
        cy.get('.cvat-item-open-task-button').click();

        cy.contains('a', `Job #${jobId}`).click();
        cy.get(breadcrumb).contains('[aria-current="page"]', `Job #${jobId}`).should('be.visible');
        cy.get('.cvat-header-projects-button').should('not.exist');
        cy.get(browseButton).click();
        cy.get('[role="menu"]').contains('[role="menuitem"]', /^Tasks$/).focus();
        cy.realPress('Enter');

        cy.location('pathname').should('equal', '/tasks');
        cy.location('search').should('equal', '');
        cy.get('.cvat-tasks-page-search-bar input').should('have.value', '');
        cy.get('.cvat-header-tasks-button').should('be.visible');
        cy.get(browseButton).should('not.exist');
    });

    it('opens the default job list through the task breadcrumb', () => {
        const { taskId, jobIds: [jobId] } = resources.projectTask;
        const taskPath = `/tasks/${taskId}`;
        const search = '?sort=id&page=1&pageSize=10';
        cy.visit(`${taskPath}${search}`);
        cy.contains('a', `Job #${jobId}`).click();

        cy.get(breadcrumb).contains('a', projectTaskName).should('have.attr', 'href', taskPath).click();
        cy.location('pathname').should('equal', taskPath);
        cy.location('search').should('equal', '');
    });
});
