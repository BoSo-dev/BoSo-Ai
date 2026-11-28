"""검토용 BoSo-server/app/modules/chat/client.py 교체 코드. 서버에는 아직 적용하지 않았다."""

from app.core.errors import AppError
from app.modules.chat.schemas import ModelReply

from boso_ai.backend import generate_chat_reply


def generate(settings, payload):
    reply = generate_chat_reply(settings, payload, error_factory=AppError)
    return ModelReply.model_validate(reply.model_dump(mode="json"))
