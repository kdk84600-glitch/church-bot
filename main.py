from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler, ConversationHandler, filters
)
from telegram import ReplyKeyboardRemove

# 1. Config에서 변수 가져오기
# (기존 변수들 + 관리자용 ADMIN_... 변수가 모두 포함됨)
from config import (
    TOKEN, ASK_NAME, ASK_PHONE, ASK_CODE, MAIN_MENU,
    RES_DATE, RES_TIME, RES_END_TIME, RES_ROOM, RES_LEADER, RES_GUEST, RES_CONFIRM, INQUIRY,
    ADMIN_MENU, ADMIN_PROCESS_RES, ADMIN_STATS, ADMIN_NOTICE
)

# 2. Handlers에서 함수 가져오기
# (기존 함수들 + 관리자용 admin_... 함수가 모두 포함됨)
from handlers import (
    start, force_menu, cancel, end_program,
    receive_reg_name, receive_reg_phone, receive_reg_code,
    start_reserve, receive_res_date, receive_res_time, receive_res_end_time, 
    receive_res_room, receive_res_leader, receive_res_guest, receive_res_confirm,
    show_my_reservations, error_handler,
    start_inquiry, receive_inquiry,
    admin_start, admin_check_pending, admin_process_res, admin_execute_res, show_talent_list, check_alarms, ask_stats_year, show_stats, ask_notice_msg, send_notice_broadcast
)

if __name__ == '__main__':
    # .env 토큰 체크
    if not TOKEN:
        print("❌ .env 파일에서 TELEGRAM_TOKEN을 찾을 수 없습니다.")
        exit()

    application = ApplicationBuilder().token(TOKEN).build()
    
    # [★추가됨] 스케줄러(JobQueue) 등록
    # 60초(1분)마다 check_alarms 함수를 실행합니다.
    if application.job_queue:
        application.job_queue.run_repeating(check_alarms, interval=60, first=10)
        print("⏰ 자동 알림 스케줄러 가동됨 (주기: 60초)")

    # -----------------------------------------------------------
    # [핸들러 A] 관리자용 (Admin) - ★ 새로 추가된 부분
    # -----------------------------------------------------------
    
    # [관리자용 핸들러]
    admin_conv_handler = ConversationHandler(
        entry_points=[CommandHandler("admin", admin_start)],
        states={
            ADMIN_MENU: [
                MessageHandler(filters.Regex("^대기 예약 관리$"), admin_check_pending),
                MessageHandler(filters.Regex("^통계 조회$"), ask_stats_year),
                
                # [추가] 공지 버튼 연결
                MessageHandler(filters.Regex("^전체 공지 발송$"), ask_notice_msg),
                
                MessageHandler(filters.Regex("^메인으로 돌아가기$"), start),
            ],
            ADMIN_PROCESS_RES: [
                MessageHandler(filters.Regex(r"^[\d,\s]+$"), admin_process_res),
                MessageHandler(filters.Regex(r"^(확정|거절|취소)"), admin_execute_res)
            ],
            ADMIN_STATS: [
                MessageHandler(filters.Regex(r"^\d{4}$"), show_stats)
            ],
            
            # [추가] 공지 메시지 입력 상태
            ADMIN_NOTICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, send_notice_broadcast)
            ]
        },
        fallbacks=[CommandHandler("cancel", admin_start)]
    )

    # -----------------------------------------------------------
    # [핸들러 B] 일반 사용자용 (User) - ★ 기존 코드 100% 유지
    # -----------------------------------------------------------
    user_conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("menu", force_menu)
        ],
        states={
            # [회원가입]
            ASK_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_reg_name)],
            ASK_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_reg_phone)],
            ASK_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_reg_code)],
            
            # [메인 메뉴]
            MAIN_MENU: [
                MessageHandler(filters.Regex("^예약하기$"), start_reserve),
                MessageHandler(filters.Regex("^나의 예약$"), show_my_reservations),
                MessageHandler(filters.Regex("^재능자 찾기$"), show_talent_list),
                MessageHandler(filters.Regex("^문의하기$"), start_inquiry),
                MessageHandler(filters.Regex("^기능종료$"), end_program),
            ],
            
            # [문의하기]
            INQUIRY: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_inquiry)],
            
            # [예약 프로세스] - (30분 단위 시간 로직 포함됨)
            RES_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_res_date)],
            RES_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_res_time)],
            
            # [중요] 종료 시간 입력 단계 유지 확인 완료
            RES_END_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_res_end_time)],
            
            RES_ROOM: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_res_room)],
            RES_LEADER: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_res_leader)],
            RES_GUEST: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_res_guest)],
            RES_CONFIRM: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_res_confirm)],
        },
        # [수정] /cancel을 누르거나, /admin을 누르면 대화가 종료되도록 설정
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("admin", cancel) # admin을 쳐도 일단 취소(종료) 처리
        ]
    )

    # 3. 봇에 핸들러 등록 (관리자용, 사용자용 둘 다 등록)
    application.add_handler(admin_conv_handler)
    application.add_handler(user_conv_handler)
    application.add_error_handler(error_handler)
    
    print("---------------------------------------------------")
    print("🕊️ 교회 봇 (예약 시스템 + 관리자 기능) 정상 작동 중...")
    print("---------------------------------------------------")
    
    application.run_polling()