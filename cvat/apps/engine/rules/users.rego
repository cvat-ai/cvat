package users

import rego.v1

import data.utils
import data.organizations

# input: {
#     "scope": <"list"|"view"|"delete"|"schedule:deletion"|"update:email"|"update:personal_data"|
#         "update:permissions"> or null,
#     "auth": {
#         "user": {
#             "id": <num>,
#             "privilege": <"admin"|"user"|"worker"> or null
#         },
#         "organization": {
#             "id": <num>,
#             "owner": {
#                 "id": <num>
#             },
#             "user": {
#                 "role": <"owner"|"maintainer"|"supervisor"|"worker"> or null
#             }
#         } or null,
#     },
#     "resource": {
#         "id": <num>,
#         "membership": {
#             "role": <"owner"|"maintainer"|"supervisor"|"worker"> or null
#         }
#     } or null,
# }

default allow := false

allow if {
    utils.is_admin
}

allow if {
    input.scope == utils.LIST
    utils.is_sandbox
}

allow if {
    input.scope == utils.LIST
    organizations.is_member
}

allow if {
    input.scope == utils.VIEW
    input.resource.id == input.auth.user.id
}

allow if {
    input.scope == utils.VIEW
    organizations.is_member
    input.resource.membership.role != null
}

allow if {
    input.scope in {utils.UPDATE_PERSONAL_DATA, utils.DELETE, utils.SCHEDULE_DELETION}
    input.auth.user.id == input.resource.id
}

base_filter := {} if { # Django Q object to filter list of entries
    utils.is_admin
} else := qobject if {
    utils.is_sandbox
    qobject := {"id": input.auth.user.id}
} else := {} if {
    utils.is_organization
}

filter := utils.add_organization_filter(base_filter, ["memberships__organization"])
