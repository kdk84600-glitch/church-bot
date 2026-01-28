import os
import logging
from dotenv import load_dotenv

# 1. 환경변수 로드
load_dotenv()
TOKEN = os.getenv("TELEGRAM_TOKEN")
SHEET_NAME = os.getenv("SHEET_NAME")
admin_env = os.getenv("ADMIN_IDS")

if admin_env:
    ADMIN_IDS = [int(x.strip()) for x in admin_env.split(",")]
else:
    ADMIN_IDS = []

# 2. 로깅 설정
logging.basicConfig(
    format='%(asctime)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# 3. 대화 상태(State) 상수 정의

# [공통]
ASK_NAME, ASK_PHONE, ASK_CODE = range(3)
MAIN_MENU = 10

# [교회 봇 전용 - 이용자]
RES_DATE, RES_TIME, RES_END_TIME, RES_ROOM, RES_LEADER, RES_GUEST, RES_CONFIRM = range(20, 27)
INQUIRY = 30

# [교회 봇 전용 - 관리자] (★ 새로 추가된 부분)
ADMIN_MENU = 50
ADMIN_PROCESS_RES = 51  # 예약 승인/거절 처리 단계

# 4. 사용자 출력 메시지 (MESSAGES)
MESSAGES = {
    # --- 회원가입 ---
    "welcome": "반갑습니다! 청년회 봇 사용을 위해 등록이 필요합니다.\n\n1. 먼저 **성함(실명)**을 입력해주세요. (예: 홍길동)",
    "welcome_back": "환영합니다, {name}님! 👋\n원하시는 기능을 선택해주세요.\n(버튼이 보이지 않으면 /menu 를 입력하세요)",
    "ask_phone": "✅ 확인되었습니다: {name}\n\n2. **연락처**를 입력해주세요.\n(예: 010-1234-5678)",
    "ask_code": "✅ 연락처 저장 완료.\n\n3. 마지막으로 **고유번호(14자리)**를 입력해주세요.\n(예: 12345678-12345)",
    "processing": "⏳ 정보를 저장하고 중복을 확인 중입니다...",
    "reg_success": "🎉 **가입 완료!**\n\n👤 성함: {name}\n📱 연락처: {phone}\n\n아래 메뉴에서 버튼을 눌러주세요.",
    "err_name": "❌ 이름은 2글자 이상이어야 합니다. 다시 입력해주세요.",
    "err_phone": "❌ 형식이 올바르지 않습니다. (예: 010-1234-5678)",
    "err_code": "❌ 고유번호 형식을 확인해주세요. (예: 12345678-12345)",
    "err_general": "🔥 시스템 오류가 발생했습니다: {error}",

    # --- 예약 시스템 (수정됨) ---
    "res_start": "📅 **예약 날짜**를 입력해주세요.\n(예: 2026-01-20)\n\n*중단하려면 /cancel 입력*",
    
    # [수정됨] 시작 시간 안내
    "res_time": "⏰ **시작 시간**을 입력해주세요.\n(30분 단위, 예: 14:00, 14:30)",
    
    # [추가됨] 종료 시간 안내
    "res_end_time": "⏰ **종료 시간**을 입력해주세요.\n(30분 단위, 예: 16:00, 16:30)\n\nℹ️ 시작 시간보다 늦어야 합니다.",
    
    "res_room": "🏠 **이용할 장소**를 선택해주세요.",
    "res_leader": "👨‍🏫 **인도자**가 본인({name})이 맞습니까?",
    "res_leader_input": "👨‍🏫 실제 인도자의 **성함**을 입력해주세요.",
    "res_guest": "👥 **섭외자 명단**을 입력해주세요.\n(쉼표로 구분, 예: 홍길동,김철수)\n\n*없으면 '없음' 입력*",
    "res_confirm": "📋 **예약 정보를 확인해주세요**\n\n📅 날짜: {date}\n⏰ 시간: {start} ~ {end}\n🏠 장소: {room}\n👨‍🏫 인도자: {leader}\n👥 섭외자: {guest}\n\n이대로 예약하시겠습니까?",
    "res_done": "🎉 **예약이 완료되었습니다!**\n상태: 대기 (관리자 확인 후 확정됩니다)",

    # --- 예약 에러 ---
    "err_date_fmt": "❌ 날짜 형식이 틀렸습니다. (예: 2026-01-20)",
    "err_date_past": "❌ 지난 날짜는 예약할 수 없습니다.",
    "err_date_limit": "❌ 예약은 오늘로부터 2주 이내까지만 가능합니다.",
    "err_time_fmt": "❌ 시간 형식이 틀렸습니다. (예: 14:00)",
    
    # [수정됨] 30분 단위 에러 메시지
    "err_time_unit": "❌ 30분 단위로만 입력 가능합니다. (00분 또는 30분)",
    "err_time_order": "❌ 종료 시간은 시작 시간보다 뒤여야 합니다.",
    
    "err_room_full": "🔒 선택하신 시간에 해당 장소는 이미 예약이 있습니다.\n다른 시간을 선택하거나 다른 방을 선택해주세요.",

    # --- 기타 ---
    "inquiry_start": "📩 **문의하실 내용**을 입력해주세요.\n관리자에게 즉시 전달됩니다.\n\n*취소하려면 /cancel 입력*",
    "inquiry_done": "✅ 관리자에게 문의가 전달되었습니다. 확인 후 답변드리겠습니다.",
    "cancel": "작업이 취소되었습니다. /menu 명령어로 메뉴를 불러오세요."
}

# [config.py] 맨 아래에 추가
ADMIN_STATS = 52
ADMIN_NOTICE = 53