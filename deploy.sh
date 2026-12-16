#!/usr/bin/env bash
# One-command deploy.
#
#   ./deploy.sh <cli-profile> <catalog> [schema]
#
# Three bundle commands rather than one, for a reason that cannot be worked around: Genie validates
# a space's tables when the space is created, and also rejects a space that has no tables. So the
# tables have to exist before the space can be created.
#
#   1  deploy the schema and the provisioning job
#   2  run the job: synthetic data, term index, parameter registry, SQL functions
#   3  deploy again: the Genie space, now that its tables exist
set -euo pipefail

PROFILE="${1:?usage: ./deploy.sh <cli-profile> <catalog> [schema]}"
CATALOG="${2:?usage: ./deploy.sh <cli-profile> <catalog> [schema]}"
SCHEMA="${3:-docfinder}"
TARGET="${TARGET:-dev}"

VARS=(--var="catalog=${CATALOG}" --var="schema=${SCHEMA}")
COMMON=(-t "${TARGET}" -p "${PROFILE}" "${VARS[@]}")

echo "==> 1/3  schema and provisioning job"
databricks bundle deploy "${COMMON[@]}" --select docfinder_schema --select provision

echo
echo "==> 2/3  building data, index and SQL functions (a few minutes)"
databricks bundle run provision "${COMMON[@]}"

echo
echo "==> 3/3  Genie space"
databricks bundle deploy "${COMMON[@]}"

echo
echo "Done. Open the Genie space '$(grep -A1 'space_title:' databricks.yml | grep default: | cut -d'"' -f2 || echo 'Fleet, Voyage & Port Lookup')' and try:"
echo "  crew list for Gulf Star"
echo "  port restrictions at Rotterdam"
echo "  port call checklist for Gulf Star at Singapore"
echo
echo "Remove everything:  databricks bundle destroy -t ${TARGET} -p ${PROFILE} ${VARS[*]}"
