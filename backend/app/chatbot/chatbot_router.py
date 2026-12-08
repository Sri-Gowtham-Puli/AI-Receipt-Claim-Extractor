import logging
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.chatbot.chatbot_schemas import ChatRequest, ChatResponse
from app.chatbot.chatbot_service import (
    ADMIN_SUGGESTED_QUESTIONS,
    EMPLOYEE_SUGGESTED_QUESTIONS,
    handle_chat_question,
)
from app.database.session import get_db
from app.models.models import User
from app.utils.constants import UserRole
from app.utils.security import get_current_user, limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chatbot", tags=["AI Expense Assistant"])


@router.get("/suggestions")
def get_chatbot_suggestions(
    current_user: User = Depends(get_current_user),
) -> Dict[str, object]:
    suggestions: List[str] = (
        ADMIN_SUGGESTED_QUESTIONS
        if current_user.role == UserRole.ADMIN.value
        else EMPLOYEE_SUGGESTED_QUESTIONS
    )
    return {
        "role": current_user.role,
        "suggested_questions": suggestions,
    }


@router.post("/chat", response_model=ChatResponse)
@limiter.limit("40/minute")
def chat_with_assistant(
    request: Request,
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return handle_chat_question(db=db, user=current_user, question=payload.question)
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception("Unexpected error in /api/chatbot/chat for user %s", current_user.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AI Expense Assistant encountered an error while processing your request. Please try again.",
        )
