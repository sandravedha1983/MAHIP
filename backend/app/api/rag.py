from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.agents.rag_agent import retrieve_medical_knowledge
from app.core.security import CurrentUser, get_current_user


router = APIRouter(
    prefix="/rag",
    tags=["Medical Knowledge RAG"],
)


class RAGRequest(BaseModel):
    query: str = Field(
        ...,
        min_length=3,
        description="Medical knowledge query",
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=10,
    )


@router.post("/search")
def search_knowledge(request: RAGRequest, _user: CurrentUser = Depends(get_current_user)):

    if not request.query.strip():
        raise HTTPException(
            status_code=400,
            detail="Query cannot be empty.",
        )

    response = retrieve_medical_knowledge(
        request.query,
        request.top_k,
    )
    response["status"] = "completed" if response["result_count"] else "no_relevant_sources"
    response["answer"] = (
        "Relevant local knowledge sources were retrieved. Review the excerpts with a qualified professional."
        if response["result_count"]
        else "No sufficiently relevant local knowledge source was found for this question."
    )
    return response
