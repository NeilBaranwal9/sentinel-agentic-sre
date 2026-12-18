from __future__ import annotations

import json
from typing import Any

from botocore.exceptions import ClientError

from sentinel_agent.aws.client_factory import AWSClientFactory


def build_least_privilege_role_specs(
    *,
    s3_bucket: str,
    sqs_queue_arn: str,
    dynamodb_table_name: str,
    region: str = "us-east-1",
    account_id: str = "000000000000",
    role_prefix: str = "sentinel",
) -> list[dict[str, Any]]:
    """Return strict role-separated IAM specifications for Sentinel workloads."""
    ecs_trust = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"Service": "ecs-tasks.amazonaws.com"},
                "Action": "sts:AssumeRole",
                "Condition": {
                    "StringEquals": {"aws:SourceAccount": account_id},
                },
            }
        ],
    }

    return [
        {
            "role_name": f"{role_prefix}-investigation-role",
            "duty": "Telemetry Investigation (Read-Only)",
            "description": (
                "Read-only telemetry and metadata access; cannot modify S3 or mutate infra."
            ),
            "trust_policy": ecs_trust,
            "inline_policy_name": "sentinel-investigation-least-privilege",
            "policy_document": {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "ReadOnlyTelemetryAndState",
                        "Effect": "Allow",
                        "Action": [
                            "logs:FilterLogEvents",
                            "logs:GetLogEvents",
                            "cloudwatch:GetMetricData",
                            "cloudwatch:DescribeAlarms",
                            "dynamodb:GetItem",
                            "dynamodb:Query",
                        ],
                        "Resource": [
                            f"arn:aws:logs:{region}:{account_id}:log-group:/sentinel/*",
                            f"arn:aws:cloudwatch:{region}:{account_id}:alarm:sentinel-*",
                            f"arn:aws:dynamodb:{region}:{account_id}:table/{dynamodb_table_name}",
                            f"arn:aws:dynamodb:{region}:{account_id}:table/{dynamodb_table_name}/index/*",
                        ],
                    },
                    {
                        "Sid": "ConsumeIncidentQueue",
                        "Effect": "Allow",
                        "Action": [
                            "sqs:ReceiveMessage",
                            "sqs:DeleteMessage",
                            "sqs:GetQueueAttributes",
                        ],
                        "Resource": [sqs_queue_arn],
                    },
                ],
            },
            "expected_allow": ["dynamodb:GetItem", "logs:GetLogEvents"],
            "expected_deny": ["s3:DeleteBucket", "iam:CreateUser"],
        },
        {
            "role_name": f"{role_prefix}-storage-role",
            "duty": "Artifact & Postmortem Storage",
            "description": (
                "Scoped S3 artifact read/write on Sentinel prefix; denies destructive bucket ops."
            ),
            "trust_policy": ecs_trust,
            "inline_policy_name": "sentinel-storage-least-privilege",
            "policy_document": {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "ScopedArtifactObjects",
                        "Effect": "Allow",
                        "Action": ["s3:PutObject", "s3:GetObject"],
                        "Resource": [
                            f"arn:aws:s3:::{s3_bucket}/incidents/*",
                            f"arn:aws:s3:::{s3_bucket}/postmortems/*",
                        ],
                    },
                    {
                        "Sid": "ExplicitDenyDestructiveStorage",
                        "Effect": "Deny",
                        "Action": ["s3:DeleteBucket", "s3:PutBucketPolicy"],
                        "Resource": [f"arn:aws:s3:::{s3_bucket}"],
                    },
                ],
            },
            "expected_allow": ["s3:PutObject", "s3:GetObject"],
            "expected_deny": ["s3:DeleteBucket", "iam:CreateRole"],
        },
        {
            "role_name": f"{role_prefix}-remediation-role",
            "duty": "Approval-Gated Service Rollout",
            "description": (
                "Scoped service rollout permissions only; explicitly denies IAM escalation."
            ),
            "trust_policy": ecs_trust,
            "inline_policy_name": "sentinel-remediation-least-privilege",
            "policy_document": {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "ScopedECSUpdateService",
                        "Effect": "Allow",
                        "Action": ["ecs:DescribeServices", "ecs:UpdateService"],
                        "Resource": [
                            f"arn:aws:ecs:{region}:{account_id}:service/sentinel-cluster/sentinel-*",
                        ],
                    },
                    {
                        "Sid": "DenyPrivilegeEscalation",
                        "Effect": "Deny",
                        "Action": ["iam:*", "sts:AssumeRole"],
                        "Resource": ["*"],
                    },
                ],
            },
            "expected_allow": ["ecs:UpdateService"],
            "expected_deny": ["iam:CreateUser", "s3:PutObject"],
        },
    ]


def validate_iam_policy_least_privilege(policy_doc: dict[str, Any]) -> dict[str, Any]:
    """Check IAM policy statements statically for wildcards, NotAction, and overly broad grants."""
    violations: list[str] = []
    statements = policy_doc.get("Statement", [])
    if not isinstance(statements, list) or not statements:
        return {"valid": False, "violations": ["Policy has no Statement array."]}

    for idx, stmt in enumerate(statements):
        if not isinstance(stmt, dict):
            violations.append(f"Statement {idx} is not an object.")
            continue
        effect = str(stmt.get("Effect", ""))
        actions = stmt.get("Action", [])
        if isinstance(actions, str):
            actions = [actions]
        resources = stmt.get("Resource", [])
        if isinstance(resources, str):
            resources = [resources]

        if "NotAction" in stmt:
            violations.append(f"Statement {idx} uses NotAction, violating strict allowlisting.")

        if effect == "Allow":
            if "*" in actions and "*" in resources:
                violations.append(
                    f"Statement {idx} grants full wildcard Action='*' on Resource='*'."
                )
            for act in actions:
                if act.endswith(":*") and "*" in resources:
                    violations.append(
                        f"Statement {idx} pairs broad service wildcard '{act}' with Resource='*'."
                    )

    return {
        "valid": len(violations) == 0,
        "statement_count": len(statements),
        "violations": violations,
    }


class IAMPermissionManager:
    """Create, validate, and simulate least-privilege IAM roles in LocalStack."""

    def __init__(self, factory: AWSClientFactory, client: Any | None = None) -> None:
        self._factory = factory
        self._injected_client = client

    def _iam(self) -> Any:
        return (
            self._injected_client
            if self._injected_client is not None
            else self._factory.client("iam")
        )

    def ensure_and_audit_roles(self, *, sqs_queue_arn: str) -> dict[str, Any]:
        """Provision Sentinel least-privilege roles in LocalStack IAM and evaluate policies."""
        iam = self._iam()
        specs = build_least_privilege_role_specs(
            s3_bucket=self._factory.settings.aws_s3_bucket,
            sqs_queue_arn=sqs_queue_arn,
            dynamodb_table_name=self._factory.settings.aws_dynamodb_table_name,
            region=self._factory.settings.aws_region,
        )

        role_results: list[dict[str, Any]] = []
        all_static_valid = True

        for spec in specs:
            rname = str(spec["role_name"])
            trust_json = json.dumps(spec["trust_policy"])
            policy_doc = spec["policy_document"]
            policy_json = json.dumps(policy_doc)

            try:
                role_arn = str(iam.get_role(RoleName=rname)["Role"]["Arn"])
                iam.update_assume_role_policy(RoleName=rname, PolicyDocument=trust_json)
            except ClientError:
                role_arn = str(
                    iam.create_role(
                        RoleName=rname,
                        AssumeRolePolicyDocument=trust_json,
                        Description=str(spec["description"]),
                    )["Role"]["Arn"]
                )

            iam.put_role_policy(
                RoleName=rname,
                PolicyName=str(spec["inline_policy_name"]),
                PolicyDocument=policy_json,
            )

            static_check = validate_iam_policy_least_privilege(policy_doc)
            if not static_check["valid"]:
                all_static_valid = False

            sim_results: list[dict[str, str]] = []
            resource_target = self._simulation_target_resource(spec, policy_doc)
            try:
                all_actions = list(spec["expected_allow"]) + list(spec["expected_deny"])
                sim = iam.simulate_principal_policy(
                    PolicySourceArn=role_arn,
                    ActionNames=all_actions,
                    ResourceArns=[resource_target],
                )
                for ev in sim.get("EvaluationResults", []):
                    sim_results.append(
                        {
                            "action": str(ev.get("EvalActionName", "")),
                            "decision": str(ev.get("EvalDecision", "")),
                        }
                    )
            except ClientError as exc:
                sim_results.append(
                    {"action": "simulate_principal_policy", "decision": f"error: {exc}"}
                )

            role_results.append(
                {
                    "role_name": rname,
                    "role_arn": role_arn,
                    "duty": spec["duty"],
                    "description": spec["description"],
                    "static_validation": static_check,
                    "policy_document": policy_doc,
                    "simulation_checks": sim_results,
                }
            )

        return {
            "all_static_checks_passed": all_static_valid,
            "iam_enforcement_note": (
                "LocalStack Community validates role creation, inline policies, and "
                "simulate_principal_policy statically/via API; runtime ENFORCE_IAM=1 requires "
                "LocalStack Pro or real AWS IAM."
            ),
            "roles": role_results,
        }

    def audit_live_roles(
        self,
        *,
        sqs_queue_arn: str,
        account_id: str,
    ) -> dict[str, Any]:
        """Read Terraform-managed live IAM roles & evaluate real AWS iam:SimulatePrincipalPolicy."""
        iam = self._iam()
        specs = build_least_privilege_role_specs(
            s3_bucket=self._factory.settings.aws_s3_bucket,
            sqs_queue_arn=sqs_queue_arn,
            dynamodb_table_name=self._factory.settings.aws_dynamodb_table_name,
            region=self._factory.settings.aws_region,
            account_id=account_id,
            role_prefix=self._factory.settings.aws_iam_role_prefix,
        )

        role_results: list[dict[str, Any]] = []
        all_static_valid = True
        for spec in specs:
            rname = str(spec["role_name"])
            policy_name = str(spec["inline_policy_name"])
            role_arn = str(iam.get_role(RoleName=rname)["Role"]["Arn"])
            raw_policy = iam.get_role_policy(RoleName=rname, PolicyName=policy_name)[
                "PolicyDocument"
            ]
            policy_doc: dict[str, Any] = (
                json.loads(raw_policy) if isinstance(raw_policy, str) else dict(raw_policy)
            )
            static_check = validate_iam_policy_least_privilege(policy_doc)
            if not static_check["valid"]:
                all_static_valid = False

            all_actions = list(spec["expected_allow"]) + list(spec["expected_deny"])
            resource_target = self._simulation_target_resource(spec, policy_doc)
            sim = iam.simulate_principal_policy(
                PolicySourceArn=role_arn,
                ActionNames=all_actions,
                ResourceArns=[resource_target],
            )
            sim_results = [
                {
                    "action": str(ev.get("EvalActionName", "")),
                    "decision": str(ev.get("EvalDecision", "")),
                }
                for ev in sim.get("EvaluationResults", [])
            ]
            role_results.append(
                {
                    "role_name": rname,
                    "role_arn": role_arn,
                    "duty": spec["duty"],
                    "description": spec["description"],
                    "static_validation": static_check,
                    "policy_document": policy_doc,
                    "simulation_checks": sim_results,
                }
            )

        return {
            "all_static_checks_passed": all_static_valid,
            "iam_enforcement_note": (
                "Verified read-only against live AWS IAM via iam:GetRole, iam:GetRolePolicy, "
                "and real iam:SimulatePrincipalPolicy."
            ),
            "roles": role_results,
        }

    @staticmethod
    def _simulation_target_resource(spec: dict[str, Any], policy_doc: dict[str, Any]) -> str:
        name = str(spec.get("role_name", ""))
        if "storage" in name:
            stmts = policy_doc.get("Statement", [])
            if stmts and stmts[0].get("Resource"):
                return str(stmts[0]["Resource"][0])
        if "investigation" in name:
            stmts = policy_doc.get("Statement", [])
            if stmts and len(stmts[0].get("Resource", [])) >= 3:
                return str(stmts[0]["Resource"][2])
        if "remediation" in name:
            stmts = policy_doc.get("Statement", [])
            if stmts and stmts[0].get("Resource"):
                return str(stmts[0]["Resource"][0])
        return "*"
