from fastapi import APIRouter, HTTPException

from app.llm import llm_client
from app.schemas import ExampleRequest, ExampleResponse

router = APIRouter()


@router.post("/example", response_model=ExampleResponse)
async def example(req: ExampleRequest) -> ExampleResponse:
    """Placeholder. Replace with real endpoints once the problem is picked."""
    try:
        text = await llm_client.complete(req.input)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return ExampleResponse(result=text)
