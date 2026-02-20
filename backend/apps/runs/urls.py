import uuid
from typing import Any

from ninja.errors import HttpError
from django.urls import path
from ninja import NinjaAPI, Schema
from ninja.files import UploadedFile
from django.http import HttpResponse

from apps.runs.models import AnalysisRun
from apps.runs.services import create_run_from_uploads, create_sample_run, create_run_from_fixture, start_analysis


api = NinjaAPI(title="Learning Insight Loop API", version="1.0")


class RunSummary(Schema):
    id: str
    status: str
    current_agent: str
    progress: int
    subject: str
    class_name: str
    learning_objective: str
    pdf_filename: str
    source_files: list
    document: dict
    assessment: dict
    analysis: dict
    review: dict
    trace: list
    errors: list


class CreateRunResponse(Schema):
    run_id: str
    status: str
    current_agent: str
    progress: int
    document: dict
    assessment: dict


class ReviewPayload(Schema):
    assessment: dict[str, Any] | None = None


class AnalyzeResponse(Schema):
    run_id: str
    status: str
    current_agent: str
    progress: int


def serialize_run(run: AnalysisRun) -> dict:
    return {
        "id": str(run.id),
        "status": run.status,
        "current_agent": run.current_agent,
        "progress": run.progress,
        "subject": run.subject,
        "class_name": run.class_name,
        "learning_objective": run.learning_objective,
        "pdf_filename": run.pdf_filename,
        "source_files": run.source_files,
        "document": run.document,
        "assessment": run.assessment,
        "analysis": run.analysis,
        "review": run.review,
        "trace": run.trace,
        "errors": run.errors,
    }


@api.post("/runs", response=CreateRunResponse)
def create_run(request):
    subject = request.POST.get("subject", "")
    class_name = request.POST.get("class_name", "")
    learning_objective = request.POST.get("learning_objective", "")
    if not subject or not class_name or not learning_objective:
        raise HttpError(400, "subject, class_name e learning_objective sono richiesti.")
    uploaded_files = request.FILES.getlist("pdf_files")
    if not uploaded_files:
        single = request.FILES.get("pdf_file")
        if single:
            uploaded_files = [single]
    if not uploaded_files:
        raise HttpError(400, "Upload almeno un PDF.")
    run = create_run_from_uploads(
        subject=subject,
        class_name=class_name,
        learning_objective=learning_objective,
        uploaded_files=uploaded_files,
    )
    return {
        "run_id": str(run.id),
        "status": run.status,
        "current_agent": run.current_agent,
        "progress": run.progress,
        "document": run.document,
        "assessment": run.assessment,
    }


@api.get("/runs/{run_id}", response=RunSummary)
def get_run(request, run_id: str):
    return serialize_run(AnalysisRun.objects.get(pk=run_id))


@api.post("/runs/{run_id}/review-extraction", response=RunSummary)
def review_extraction(request, run_id: str, payload: ReviewPayload):
    run = AnalysisRun.objects.get(pk=run_id)
    if payload.assessment:
        run.assessment = payload.assessment
    run.document["needs_review"] = False
    run.status = AnalysisRun.Status.READY
    run.progress = max(run.progress, 25)
    run.save()
    return serialize_run(run)


@api.post("/runs/{run_id}/analyze", response=AnalyzeResponse)
def analyze_run(request, run_id: str):
    run = start_analysis(uuid.UUID(run_id))
    return {
        "run_id": str(run.id),
        "status": run.status,
        "current_agent": run.current_agent,
        "progress": run.progress,
    }


@api.get("/runs/{run_id}/results", response=RunSummary)
def get_results(request, run_id: str):
    run = AnalysisRun.objects.get(pk=run_id)
    return serialize_run(run)


@api.get("/runs/{run_id}/export.md")
def export_markdown(request, run_id: str):
    run = AnalysisRun.objects.get(pk=run_id)
    report = run.review.get("final_report") or ""
    return HttpResponse(report, content_type="text/markdown; charset=utf-8")


@api.post("/dev/sample-run", response=CreateRunResponse)
def sample_run(request):
    run = create_sample_run()
    return {
        "run_id": str(run.id),
        "status": run.status,
        "current_agent": run.current_agent,
        "progress": run.progress,
        "document": run.document,
        "assessment": run.assessment,
    }


@api.post("/dev/sample-run-fixture", response=CreateRunResponse)
def sample_run_fixture(request):
    run = create_run_from_fixture()
    return {
        "run_id": str(run.id),
        "status": run.status,
        "current_agent": run.current_agent,
        "progress": run.progress,
        "document": run.document,
        "assessment": run.assessment,
    }


urlpatterns = [
    path("", api.urls),
]
