import React from "react";
import { Terminal } from "lucide-react";
import type { AWSLambdaStatusResponse, AWSServiceStatusEntry } from "../../types/api";

interface AwsServiceMatrixProps {
  isLiveVerified: boolean;
  lambdaStatusData?: AWSLambdaStatusResponse | null;
  services: AWSServiceStatusEntry[];
}

export const AwsServiceMatrix: React.FC<AwsServiceMatrixProps> = ({
  isLiveVerified,
  lambdaStatusData,
  services,
}) => (
  <>
    {lambdaStatusData && lambdaStatusData.functions.length > 0 && (
      <section className="min-w-0 cs-card p-4">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold cs-text">
          <Terminal className="h-4 w-4 text-sky-400" />
          Deployed AWS Lambda Functions
        </h3>
        <div className="mt-2.5 grid gap-3 md:grid-cols-2">
          {lambdaStatusData.functions.map((fn) => (
            <div key={fn.function_name} className="rounded-lg min-w-0 cs-raised p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-mono font-semibold text-sky-600 dark:text-sky-300">
                  {fn.function_name}
                </span>
                <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-xs uppercase text-emerald-600 dark:text-emerald-300">
                  {fn.state}
                </span>
              </div>
              <div className="mt-1 text-xs cs-text-muted">
                Runtime: <code className="cs-text">{fn.runtime}</code> · Arch:{" "}
                <code className="cs-text">{fn.architectures.join(", ") || "x86_64"}</code> · Memory:{" "}
                {fn.memory_size}MB · Timeout: {fn.timeout}s
              </div>
              <div className="mt-1 truncate text-xs cs-text-muted">
                Handler: {fn.handler} · Updated: {fn.last_modified}
              </div>
            </div>
          ))}
        </div>
      </section>
    )}

    <section className="min-w-0 cs-card p-4">
      <h3 className="text-sm font-semibold cs-text">
        AWS Service Implementation Matrix ({isLiveVerified ? "Live AWS Serverless" : "LocalStack vs Terraform"})
      </h3>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b cs-border text-xs uppercase cs-text-muted">
              <th className="py-2 pr-3">Service</th>
              <th className="py-2 pr-3">Status</th>
              <th className="py-2 pr-3">Executed APIs / Operations</th>
              <th className="py-2 pr-3">Terraform Spec</th>
              <th className="py-2">Scope &amp; Notes</th>
            </tr>
          </thead>
          <tbody className="divide-y cs-border">
            {services.map((svc) => (
              <tr key={svc.service} className="align-top">
                <td className="py-2 pr-3 font-semibold cs-text">{svc.service}</td>
                <td className="py-2 pr-3">
                  <span
                    className={`inline-block rounded px-1.5 py-0.5 text-xs font-semibold uppercase ${
                      svc.status === "live_aws" || svc.status === "live_localstack"
                        ? "bg-emerald-500/20 text-emerald-600 dark:text-emerald-300"
                        : svc.status === "terraform_validated_only"
                          ? "bg-sky-500/20 text-sky-600 dark:text-sky-300"
                          : "cs-raised cs-text-secondary"
                    }`}
                  >
                    {svc.localstack_state}
                  </span>
                </td>
                <td className="py-2 pr-3 font-mono text-xs cs-text-secondary">{svc.botocore_api}</td>
                <td className="py-2 pr-3 font-mono text-xs text-sky-600 dark:text-sky-300">{svc.terraform_file}</td>
                <td className="py-2 cs-text-muted">{svc.limitations}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  </>
);
