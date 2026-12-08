from typing import Any, Dict, List
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)


class ChatResponse(BaseModel):
    question: str
    answer: str
    role: str
    intent: str
    data: Dict[str, Any] = Field(default_factory=dict)
    suggested_questions: List[str] = Field(default_factory=list)
    used_llm: bool = False
    model_name: str
