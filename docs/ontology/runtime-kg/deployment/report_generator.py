#!/usr/bin/env python3
"""
Validation Report Generator
============================
Generates HTML and PDF reports from validation results.

Features:
- Executive summary (one-page overview)
- Detailed report (multi-page with violation details)
- Diff report (compare current vs. previous run)
- HTML and PDF output formats
- Persistent report storage

Usage:
    python3 report_generator.py \
        --input /tmp/validation-results.json \
        --output-dir /reports \
        --format html,pdf \
        --diff
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

from jinja2 import Environment, FileSystemLoader, select_autoescape
import plotly.graph_objects as go
import plotly.io as pio

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class ReportData:
    """Structured validation report data."""
    cluster_name: str
    timestamp: str
    duration_seconds: float
    total_queries: int
    passed: int
    failed: int
    errors: int
    total_violations: int
    results: List[Dict[str, Any]]
    health_score: float = 0.0

    def __post_init__(self):
        """Calculate derived metrics."""
        if self.total_queries > 0:
            self.health_score = (self.passed / self.total_queries) * 100
        else:
            self.health_score = 0.0


@dataclass
class DiffReport:
    """Comparison between two validation runs."""
    current: ReportData
    previous: ReportData
    new_violations: List[Dict[str, Any]] = field(default_factory=list)
    resolved_violations: List[Dict[str, Any]] = field(default_factory=list)
    persistent_violations: List[Dict[str, Any]] = field(default_factory=list)
    health_change: float = 0.0
    violations_change: int = 0

    def __post_init__(self):
        """Calculate diff metrics."""
        self.health_change = self.current.health_score - self.previous.health_score
        self.violations_change = self.current.total_violations - self.previous.total_violations


class ReportGenerator:
    """Generates validation reports in multiple formats."""

    def __init__(self, template_dir: Optional[Path] = None):
        """
        Initialize report generator.

        Args:
            template_dir: Directory containing Jinja2 templates
        """
        if template_dir is None:
            template_dir = Path(__file__).parent / "templates"

        self.template_dir = template_dir
        self.env = Environment(
            loader=FileSystemLoader(str(template_dir)),
            autoescape=select_autoescape(['html', 'xml'])
        )

        # Create template directory if needed
        template_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Report generator initialized with templates from: {template_dir}")

    def load_report(self, report_file: Path) -> ReportData:
        """Load validation report from JSON file."""
        with open(report_file, 'r') as f:
            data = json.load(f)

        return ReportData(
            cluster_name=data.get('cluster_name', 'unknown'),
            timestamp=data.get('timestamp', ''),
            duration_seconds=data.get('duration_seconds', 0),
            total_queries=data.get('total_queries', 0),
            passed=data.get('passed', 0),
            failed=data.get('failed', 0),
            errors=data.get('errors', 0),
            total_violations=data.get('total_violations', 0),
            results=data.get('results', [])
        )

    def generate_executive_summary_html(self, report: ReportData, output_file: Path):
        """Generate one-page executive summary in HTML."""
        logger.info("Generating executive summary HTML")

        # Calculate metrics
        critical_violations = sum(
            r.get('violations', 0)
            for r in report.results
            if r.get('severity') == 'CRITICAL'
        )

        warning_violations = sum(
            r.get('violations', 0)
            for r in report.results
            if r.get('severity') == 'WARNING'
        )

        # Get top violations
        top_violations = sorted(
            [r for r in report.results if r.get('violations', 0) > 0],
            key=lambda x: x.get('violations', 0),
            reverse=True
        )[:10]

        # Render template
        template = self.env.get_template('executive_summary.html')
        html = template.render(
            report=report,
            critical_violations=critical_violations,
            warning_violations=warning_violations,
            top_violations=top_violations,
            generated_at=datetime.now(timezone.utc).isoformat()
        )

        # Write output
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, 'w') as f:
            f.write(html)

        logger.info(f"Executive summary written to: {output_file}")
        return output_file

    def generate_detailed_report_html(self, report: ReportData, output_file: Path):
        """Generate detailed multi-page report in HTML."""
        logger.info("Generating detailed report HTML")

        # Group violations by category
        violations_by_category = {}
        for result in report.results:
            if result.get('violations', 0) > 0:
                category = result.get('category', 'unknown')
                if category not in violations_by_category:
                    violations_by_category[category] = []
                violations_by_category[category].append(result)

        # Group by severity
        violations_by_severity = {
            'CRITICAL': [],
            'WARNING': [],
            'INFO': []
        }
        for result in report.results:
            if result.get('violations', 0) > 0:
                severity = result.get('severity', 'WARNING')
                if severity in violations_by_severity:
                    violations_by_severity[severity].append(result)

        # Render template
        template = self.env.get_template('detailed_report.html')
        html = template.render(
            report=report,
            violations_by_category=violations_by_category,
            violations_by_severity=violations_by_severity,
            generated_at=datetime.now(timezone.utc).isoformat()
        )

        # Write output
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, 'w') as f:
            f.write(html)

        logger.info(f"Detailed report written to: {output_file}")
        return output_file

    def generate_diff_report_html(self, diff: DiffReport, output_file: Path):
        """Generate diff report comparing two runs."""
        logger.info("Generating diff report HTML")

        # Calculate trends
        trend = "improving" if diff.health_change > 0 else "degrading" if diff.health_change < 0 else "stable"

        # Render template
        template = self.env.get_template('diff_report.html')
        html = template.render(
            diff=diff,
            trend=trend,
            generated_at=datetime.now(timezone.utc).isoformat()
        )

        # Write output
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, 'w') as f:
            f.write(html)

        logger.info(f"Diff report written to: {output_file}")
        return output_file

    def html_to_pdf(self, html_file: Path, pdf_file: Path):
        """Convert HTML report to PDF using WeasyPrint."""
        try:
            from weasyprint import HTML, CSS

            logger.info(f"Converting {html_file} to PDF")

            # Custom CSS for PDF
            css = CSS(string="""
                @page {
                    size: A4;
                    margin: 2cm;
                }
                body {
                    font-family: Arial, sans-serif;
                    font-size: 10pt;
                }
                h1 {
                    color: #1f77b4;
                    page-break-before: always;
                }
                h1:first-of-type {
                    page-break-before: avoid;
                }
                table {
                    page-break-inside: avoid;
                }
            """)

            HTML(filename=str(html_file)).write_pdf(
                str(pdf_file),
                stylesheets=[css]
            )

            logger.info(f"PDF written to: {pdf_file}")
            return pdf_file

        except ImportError:
            logger.warning("WeasyPrint not installed, skipping PDF generation")
            logger.warning("Install with: pip install weasyprint")
            return None
        except Exception as e:
            logger.error(f"Failed to generate PDF: {e}")
            return None

    def generate_chart(self, report: ReportData, output_file: Path, chart_type: str = 'violations'):
        """Generate chart as PNG for embedding in reports."""
        if chart_type == 'violations':
            # Violations by severity pie chart
            critical = sum(r.get('violations', 0) for r in report.results if r.get('severity') == 'CRITICAL')
            warning = sum(r.get('violations', 0) for r in report.results if r.get('severity') == 'WARNING')

            fig = go.Figure(data=[go.Pie(
                labels=['CRITICAL', 'WARNING'],
                values=[critical, warning],
                marker=dict(colors=['#d32f2f', '#ff9800'])
            )])

            fig.update_layout(
                title='Violations by Severity',
                showlegend=True
            )

        elif chart_type == 'health':
            # Health score gauge
            fig = go.Figure(go.Indicator(
                mode="gauge+number",
                value=report.health_score,
                domain={'x': [0, 1], 'y': [0, 1]},
                title={'text': "Health Score"},
                gauge={
                    'axis': {'range': [0, 100]},
                    'bar': {'color': "green" if report.health_score > 95 else "orange" if report.health_score > 70 else "red"},
                    'steps': [
                        {'range': [0, 70], 'color': "lightgray"},
                        {'range': [70, 95], 'color': "lightgray"}
                    ],
                    'threshold': {
                        'line': {'color': "red", 'width': 4},
                        'thickness': 0.75,
                        'value': 95
                    }
                }
            ))

        # Save as PNG
        output_file.parent.mkdir(parents=True, exist_ok=True)
        pio.write_image(fig, str(output_file))
        logger.info(f"Chart saved to: {output_file}")
        return output_file

    def compare_reports(self, current: ReportData, previous: ReportData) -> DiffReport:
        """Compare two validation reports."""
        logger.info("Comparing validation reports")

        # Get current and previous violations by query
        current_violations = {
            r['query']: r for r in current.results if r.get('violations', 0) > 0
        }
        previous_violations = {
            r['query']: r for r in previous.results if r.get('violations', 0) > 0
        }

        # Find new violations (in current but not in previous)
        new_violations = [
            v for q, v in current_violations.items()
            if q not in previous_violations
        ]

        # Find resolved violations (in previous but not in current)
        resolved_violations = [
            v for q, v in previous_violations.items()
            if q not in current_violations
        ]

        # Find persistent violations (in both)
        persistent_violations = [
            {
                'query': q,
                'current': current_violations[q],
                'previous': previous_violations[q],
                'change': current_violations[q].get('violations', 0) - previous_violations[q].get('violations', 0)
            }
            for q in current_violations.keys()
            if q in previous_violations
        ]

        return DiffReport(
            current=current,
            previous=previous,
            new_violations=new_violations,
            resolved_violations=resolved_violations,
            persistent_violations=persistent_violations
        )


def main():
    """Main entrypoint for report generator."""
    parser = argparse.ArgumentParser(
        description='Generate validation reports from JSON results',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        '--input',
        type=Path,
        required=True,
        help='Input validation results JSON file'
    )
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=Path('/reports'),
        help='Output directory for reports (default: /reports)'
    )
    parser.add_argument(
        '--format',
        default='html,pdf',
        help='Output formats: html, pdf, or html,pdf (default: html,pdf)'
    )
    parser.add_argument(
        '--report-type',
        choices=['executive', 'detailed', 'both'],
        default='both',
        help='Report type to generate (default: both)'
    )
    parser.add_argument(
        '--diff',
        action='store_true',
        help='Generate diff report comparing with previous run'
    )
    parser.add_argument(
        '--previous',
        type=Path,
        help='Previous validation results for diff report'
    )
    parser.add_argument(
        '--template-dir',
        type=Path,
        help='Custom template directory (default: ./templates)'
    )
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Initialize generator
    generator = ReportGenerator(template_dir=args.template_dir)

    # Load current report
    logger.info(f"Loading validation results from: {args.input}")
    report = generator.load_report(args.input)

    # Parse output formats
    formats = [f.strip() for f in args.format.split(',')]

    # Generate timestamp for filenames
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    cluster = report.cluster_name.replace(' ', '_')

    # Create output directory
    args.output_dir.mkdir(parents=True, exist_ok=True)

    generated_files = []

    # Generate reports
    if args.report_type in ['executive', 'both']:
        html_file = args.output_dir / f"{cluster}_executive_{timestamp}.html"
        generator.generate_executive_summary_html(report, html_file)
        generated_files.append(html_file)

        if 'pdf' in formats:
            pdf_file = args.output_dir / f"{cluster}_executive_{timestamp}.pdf"
            pdf = generator.html_to_pdf(html_file, pdf_file)
            if pdf:
                generated_files.append(pdf)

    if args.report_type in ['detailed', 'both']:
        html_file = args.output_dir / f"{cluster}_detailed_{timestamp}.html"
        generator.generate_detailed_report_html(report, html_file)
        generated_files.append(html_file)

        if 'pdf' in formats:
            pdf_file = args.output_dir / f"{cluster}_detailed_{timestamp}.pdf"
            pdf = generator.html_to_pdf(html_file, pdf_file)
            if pdf:
                generated_files.append(pdf)

    # Generate diff report if requested
    if args.diff:
        if not args.previous:
            logger.error("--previous required for diff report")
            sys.exit(1)

        logger.info(f"Loading previous results from: {args.previous}")
        previous = generator.load_report(args.previous)
        diff = generator.compare_reports(report, previous)

        html_file = args.output_dir / f"{cluster}_diff_{timestamp}.html"
        generator.generate_diff_report_html(diff, html_file)
        generated_files.append(html_file)

        if 'pdf' in formats:
            pdf_file = args.output_dir / f"{cluster}_diff_{timestamp}.pdf"
            pdf = generator.html_to_pdf(html_file, pdf_file)
            if pdf:
                generated_files.append(pdf)

    # Summary
    logger.info("=" * 60)
    logger.info("Report Generation Complete")
    logger.info("=" * 60)
    logger.info(f"Generated {len(generated_files)} file(s):")
    for f in generated_files:
        logger.info(f"  - {f}")
    logger.info("=" * 60)


if __name__ == '__main__':
    main()
