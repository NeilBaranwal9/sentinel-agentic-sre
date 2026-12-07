from __future__ import annotations

import textwrap
from pathlib import Path

from sentinel_agent.schemas import PostmortemRecord


def render_postmortem_markdown(pm: PostmortemRecord) -> str:
    """Render a complete 12-section SRE postmortem document in Markdown."""
    timeline_rows = (
        "\n".join(
            f"| `{ev.timestamp.isoformat()}` | `{ev.phase}` | `{ev.actor}` | {ev.description} |"
            for ev in pm.timeline
        )
        or "| — | — | — | No recorded timeline events |"
    )
    contrib = "\n".join(f"- {item}" for item in pm.contributing_factors) or "- None identified"
    went_well = "\n".join(f"- {item}" for item in pm.what_went_well) or "- Automated detection"
    went_wrong = "\n".join(f"- {item}" for item in pm.what_went_wrong) or "- Service degradation"
    actions = (
        "\n".join(
            f"- **[{act.priority}]** `{act.owner}`: {act.description} *(status: {act.status})*"
            for act in pm.preventive_actions
        )
        or "- Follow up during sprint retrospective."
    )
    owners = ", ".join(f"`{o}`" for o in pm.action_owners) or "`sre-oncall`"
    evidence = "\n".join(f"- {item}" for item in pm.supporting_evidence) or "- Telemetry verified"

    return (
        f"# Incident Postmortem: {pm.incident_id} ({pm.service})\n\n"
        f"- **Postmortem ID:** `{pm.postmortem_id}`\n"
        f"- **Severity:** `{pm.severity}` | **Root Cause:** `{pm.root_cause_category}`\n"
        f"- **Alert Detected:** `{pm.alert_timestamp.isoformat()}`\n"
        f"- **Resolved At:** `{pm.resolved_timestamp.isoformat()}`\n"
        f"- **Mean Time To Resolution (MTTR):** `{pm.mttr_seconds:.1f}s`\n\n"
        f"## 1. Executive Summary\n{pm.executive_summary}\n\n"
        f"## 2. Impact\n{pm.impact}\n\n"
        f"## 3. Detection\n{pm.detection}\n\n"
        f"## 4. Timeline\n"
        f"| Timestamp (UTC) | Phase | Actor | Event |\n"
        f"| --- | --- | --- | --- |\n"
        f"{timeline_rows}\n\n"
        f"## 5. Root Cause\n{pm.root_cause}\n\n"
        f"## 6. Contributing Factors\n{contrib}\n\n"
        f"## 7. Resolution\n{pm.resolution}\n\n"
        f"## 8. What Went Well\n{went_well}\n\n"
        f"## 9. What Went Wrong\n{went_wrong}\n\n"
        f"## 10. Preventive Actions\n{actions}\n\n"
        f"## 11. Action Owners\n{owners}\n\n"
        f"## 12. Supporting Evidence\n{evidence}\n"
    )


def _escape_pdf_text(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_postmortem_pdf(pm: PostmortemRecord) -> bytes:
    """Generate a deterministic, valid multi-page PDF 1.4 binary from a PostmortemRecord."""
    md = render_postmortem_markdown(pm)
    raw_lines: list[tuple[str, bool]] = []
    for line in md.splitlines():
        clean = line.strip()
        if not clean:
            raw_lines.append(("", False))
            continue
        is_heading = clean.startswith("#")
        stripped = clean.lstrip("# ").replace("**", "").replace("`", "")
        for wrapped in textwrap.wrap(stripped, width=88) or [""]:
            raw_lines.append((wrapped, is_heading))

    lines_per_page = 48
    pages_lines: list[list[tuple[str, bool]]] = [
        raw_lines[i : i + lines_per_page] for i in range(0, max(1, len(raw_lines)), lines_per_page)
    ]

    # Object allocation:
    # 1: Catalog, 2: Pages, 3: F1 Helvetica, 4: F2 Helvetica-Bold
    # Then per page i: page_obj = 5 + 2*i, content_obj = 6 + 2*i
    objects: list[bytes] = []
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")

    page_refs = " ".join(f"{5 + 2 * idx} 0 R" for idx in range(len(pages_lines)))
    pages_obj = (
        f"2 0 obj\n<< /Type /Pages /Kids [{page_refs}] /Count {len(pages_lines)} >>\nendobj\n"
    )
    objects.append(pages_obj.encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n"
    )

    for idx, page_rows in enumerate(pages_lines):
        page_num = 5 + 2 * idx
        content_num = 6 + 2 * idx
        stream_cmds: list[str] = ["BT"]
        y = 752
        for text_line, is_bold in page_rows:
            font = "/F2 11 Tf" if is_bold else "/F1 9 Tf"
            escaped = _escape_pdf_text(text_line)
            stream_cmds.append(f"{font} 1 0 0 1 48 {y} Tm ({escaped}) Tj")
            y -= 14
        stream_cmds.append(
            f"/F1 8 Tf 1 0 0 1 48 28 Tm (Sentinel SRE Postmortem - Page {idx + 1}) Tj"
        )
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        objects.append(
            (
                f"{page_num} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_num} 0 R >>\nendobj\n"
            ).encode("ascii")
        )
        objects.append(
            f"{content_num} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_bytes in objects:
        offsets.append(len(buf))
        buf.extend(obj_bytes)

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(buf)


def export_postmortem_files(
    pm: PostmortemRecord,
    export_dir: Path,
) -> tuple[Path, Path]:
    """Write Markdown and PDF exports for a postmortem into export_dir."""
    export_dir.mkdir(parents=True, exist_ok=True)
    md_path = export_dir / f"{pm.incident_id}-{pm.postmortem_id}.md"
    pdf_path = export_dir / f"{pm.incident_id}-{pm.postmortem_id}.pdf"
    md_path.write_text(render_postmortem_markdown(pm), encoding="utf-8", newline="\n")
    pdf_path.write_bytes(render_postmortem_pdf(pm))
    return md_path, pdf_path
