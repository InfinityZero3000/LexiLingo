import json

from fastapi import APIRouter, Request, Security
from starlette.datastructures import FormData, UploadFile

from api.routes.ielts_grading import _verify_admin_key
from api.services.lesson_grader import LessonGrade, LessonGradeRequest, abstain, grade_lesson

router = APIRouter()


async def _grade_form(form: FormData) -> LessonGrade:
    fields = dict(form)
    audio = fields.pop("audio", None)
    if not isinstance(audio, UploadFile) or len(form.getlist("audio")) != 1:
        return abstain("invalid_answer_type")

    references = form.getlist("reference_variants")
    if (
        len(references) == 1
        and isinstance(references[0], str)
        and references[0].lstrip().startswith("[")
    ):
        fields["reference_variants"] = json.loads(references[0])
    else:
        fields["reference_variants"] = references
    body = LessonGradeRequest.model_validate(fields)
    return await grade_lesson(body, audio=audio)


@router.post(
    "/api/v1/internal/lesson-grade",
    response_model=LessonGrade,
    dependencies=[Security(_verify_admin_key)],
)
async def lesson_grade(request: Request) -> LessonGrade:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    try:
        if content_type == "multipart/form-data":
            async with request.form(max_files=1, max_fields=26) as form:
                return await _grade_form(form)
        if content_type == "application/json":
            body = LessonGradeRequest.model_validate(await request.json())
            return await grade_lesson(body)
    except Exception:
        return abstain("invalid_request")
    return abstain("unsupported_content_type")
