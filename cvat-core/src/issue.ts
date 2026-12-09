// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import quickhull from 'quickhull';

import PluginRegistry from './plugins';
import Comment, { RawCommentData } from './comment';
import User from './user';
import { ArgumentError } from './exceptions';
import type { IssueViewFormat } from './enums';
import serverProxy from './server-proxy';
import type { SerializedUser } from './server-response-types';

function validatePosition(position: number[]): void {
    if (!Array.isArray(position) || !position.length || !position.every(Number.isFinite)) {
        throw new ArgumentError('Issue position must be a non-empty array of finite numbers');
    }
}

interface RawIssueData {
    job: number;
    position: number[];
    frame: number;
    metadata?: IssueMetadata | null;
    id?: number;
    comments?: RawCommentData[];
    owner?: SerializedUser | User | null;
    resolved?: boolean;
    created_date?: string;
}

interface Issue3DView {
    format: IssueViewFormat.PERSPECTIVE_3D_V1;
    position: [number, number, number];
    target: [number, number, number];
    up: [number, number, number];
    zoom: number;
}

interface Issue2DView {
    format: IssueViewFormat.IMAGE_2D_V1;
    center: [number, number];
    scale: number;
    rotation: 0 | 90 | 180 | 270;
}

export type IssueView = Issue3DView | Issue2DView;

export interface IssueMetadata {
    /** Saved states keyed by view name within the issue. CVAT uses `perspective` for the main 3D pane. */
    views?: Partial<Record<string, IssueView>>;
}

type IssueData = Omit<RawIssueData, 'comments' | 'owner' | 'metadata'> & {
    comments: Comment[];
    owner?: User | null;
    metadata: IssueMetadata | null;
};
type IssueWriteData = Omit<RawIssueData, 'owner'> & { owner?: number };

export default class Issue {
    public readonly id?: number;
    public readonly job: number;
    public readonly frame: number;
    public readonly metadata: IssueMetadata | null;
    public readonly owner?: User;
    public readonly comments: Comment[];
    public readonly resolved?: boolean;
    public readonly createdDate?: string;
    public position?: number[];
    private readonly __internal: IssueData;

    constructor(initialData: RawIssueData) {
        const { comments, owner, ...fields } = initialData;
        let issueOwner: User | null = null;
        if (owner) issueOwner = owner instanceof User ? owner : new User(owner);
        const data: IssueData = {
            ...fields,
            metadata: fields.metadata ?? null,
            created_date: fields.created_date ?? new Date().toISOString(),
            comments: Array.isArray(comments) ? comments.map((comment) => new Comment(comment)) : [],
            owner: issueOwner,
        };

        Object.defineProperties(
            this,
            Object.freeze({
                id: {
                    get: () => data.id,
                },
                position: {
                    get: () => data.position,
                    set: (value: number[]) => {
                        validatePosition(value);
                        data.position = [...value];
                    },
                },
                job: {
                    get: () => data.job,
                },
                comments: {
                    get: () => data.comments,
                },
                frame: {
                    get: () => data.frame,
                },
                metadata: {
                    get: (): IssueMetadata | null => structuredClone(data.metadata),
                },
                createdDate: {
                    get: () => data.created_date,
                },
                owner: {
                    get: () => data.owner,
                },
                resolved: {
                    get: () => data.resolved,
                },
                __internal: {
                    get: () => data,
                },
            }),
        );
    }

    public static hull(coordinates: number[]): number[] {
        if (coordinates.length > 4) {
            const points = coordinates.reduce((acc, coord, index, arr) => {
                if (index % 2) acc.push({ x: arr[index - 1], y: coord });
                return acc;
            }, []);

            return quickhull(points)
                .map((point) => [point.x, point.y])
                .flat();
        }

        return coordinates;
    }

    // Method appends a comment to the issue
    // For a new issue it saves comment locally, for a saved issue it saves comment on the server
    public async comment(data: RawCommentData): Promise<void> {
        const result = await PluginRegistry.apiWrapper.call(this, Issue.prototype.comment, data);
        return result;
    }

    // The method resolves the issue
    // New issues are resolved locally, server-saved issues are resolved on the server
    public async resolve(user: User): Promise<void> {
        const result = await PluginRegistry.apiWrapper.call(this, Issue.prototype.resolve, user);
        return result;
    }

    // The method reopens the issue
    // New issues are reopened locally, server-saved issues are reopened on the server
    public async reopen(): Promise<void> {
        const result = await PluginRegistry.apiWrapper.call(this, Issue.prototype.reopen);
        return result;
    }

    // Save a new anchor only after the server accepts the move.
    public async move(position: number[]): Promise<void> {
        const response: RawIssueData = await PluginRegistry.apiWrapper.call(this, Issue.prototype.move, position);
        this.position = response.position;
    }

    public async saveView(viewId: string, view: IssueView): Promise<void> {
        const response: RawIssueData = await PluginRegistry.apiWrapper.call(
            this, Issue.prototype.saveView, viewId, view,
        );
        this.__internal.metadata = response.metadata ?? null;
    }

    // The method deletes the issue
    // Deletes local or server-saved issues
    public async delete(): Promise<void> {
        await PluginRegistry.apiWrapper.call(this, Issue.prototype.delete);
    }

    public serialize(): IssueWriteData {
        const data: IssueWriteData = {
            job: this.job,
            position: this.position,
            frame: this.frame,
            metadata: this.metadata,
        };

        if (typeof this.id === 'number') {
            data.id = this.id;
        }
        if (typeof this.createdDate === 'string') {
            data.created_date = this.createdDate;
        }
        if (typeof this.resolved === 'boolean') {
            data.resolved = this.resolved;
        }
        if (this.owner instanceof User) {
            data.owner = this.owner.id;
        }

        return data;
    }
}

Object.defineProperties(Issue.prototype.comment, {
    implementation: {
        writable: false,
        enumerable: false,
        value: async function implementation(this: Issue, data: RawCommentData) {
            if (typeof data !== 'object' || data === null) {
                throw new ArgumentError(`The argument "data" must be an object. Got "${data}"`);
            }
            if (typeof data.message !== 'string' || data.message.length < 1) {
                throw new ArgumentError(`Comment message must be a not empty string. Got "${data.message}"`);
            }

            const internalData = Object.getOwnPropertyDescriptor(this, '__internal').get();
            const comment = new Comment(data);
            if (typeof this.id === 'number') {
                const serialized = comment.serialize();
                serialized.issue = this.id;
                const response = await serverProxy.comments.create(serialized);
                const savedComment = new Comment(response);
                internalData.comments.push(savedComment);
            } else {
                internalData.comments.push(comment);
            }
        },
    },
});

Object.defineProperties(Issue.prototype.resolve, {
    implementation: {
        writable: false,
        enumerable: false,
        value: async function implementation(user: User) {
            if (!(user instanceof User)) {
                throw new ArgumentError(`The argument "user" must be an
                                         instance of a User class. Got "${typeof user}"`);
            }

            if (typeof this.id === 'number') {
                const response = await serverProxy.issues.update(this.id, { resolved: true });
                this.__internal.resolved = response.resolved;
            } else {
                this.__internal.resolved = true;
            }
        },
    },
});

Object.defineProperties(Issue.prototype.reopen, {
    implementation: {
        writable: false,
        enumerable: false,
        value: async function implementation() {
            if (typeof this.id === 'number') {
                const response = await serverProxy.issues.update(this.id, { resolved: false });
                this.__internal.resolved = response.resolved;
            } else {
                this.__internal.resolved = false;
            }
        },
    },
});

Object.defineProperties(Issue.prototype.delete, {
    implementation: {
        writable: false,
        enumerable: false,
        value: async function implementation() {
            const { id } = this;
            if (id >= 0) {
                await serverProxy.issues.delete(id);
            }
        },
    },
});

Object.defineProperties(Issue.prototype.move, {
    implementation: {
        writable: false,
        enumerable: false,
        value: async function implementation(this: Issue, position: number[]) {
            if (typeof this.id !== 'number') {
                throw new ArgumentError('Cannot move an unsaved issue');
            }
            validatePosition(position);
            return serverProxy.issues.update(this.id, { position: [...position] });
        },
    },
});

Object.defineProperties(Issue.prototype.saveView, {
    implementation: {
        writable: false,
        enumerable: false,
        value: async function implementation(this: Issue, viewId: string, view: IssueView) {
            if (typeof this.id !== 'number') {
                throw new ArgumentError('Cannot save a view for an unsaved issue');
            }
            return serverProxy.issues.update(this.id, { metadata: { views: { [viewId]: view } } });
        },
    },
});
