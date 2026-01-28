import re
from datetime import datetime, timedelta
from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import ContextTypes, ConversationHandler

# [수정] 콤마(,)를 확실하게 모든 줄에 넣었습니다.
from config import (
    ADMIN_IDS, MESSAGES, logger,
    ASK_NAME, ASK_PHONE, ASK_CODE,
    MAIN_MENU,
    RES_DATE, RES_TIME, RES_END_TIME, RES_ROOM, RES_LEADER, RES_GUEST, RES_CONFIRM,
    INQUIRY,
    ADMIN_MENU, ADMIN_PROCESS_RES, ADMIN_STATS, ADMIN_NOTICE # <- 콤마 확인!
)

from database import (
    get_db, get_user_by_chat_id, check_duplicate, resolve_homonyms,
    get_pending_reservations, update_reservation_status, get_chat_id_by_name,
    get_available_rooms, get_talent_list, get_today_reservations,
    get_statistics, get_all_chat_ids
)

from database import (
    get_db, get_user_by_chat_id, check_duplicate, resolve_homonyms,
    get_pending_reservations, update_reservation_status, get_chat_id_by_name,
    get_available_rooms, get_talent_list, get_today_reservations,
    get_statistics # <- 추가
)
# -----------------------------------------------------------
# [기본] 시작 및 메뉴 핸들러
# -----------------------------------------------------------

async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = context.user_data.get('user_name', '회원')
    
    # [수정] 버튼 레이아웃 변경
    keyboard = [
        ["예약하기", "나의 예약"],
        ["재능자 찾기", "문의하기"], # 재능자 찾기 추가됨
        ["기능종료"]
    ]
    reply_markup = ReplyKeyboardMarkup(
        keyboard, resize_keyboard=True, one_time_keyboard=False,
        input_field_placeholder="원하는 메뉴를 선택하세요"
    )
    
    await update.message.reply_text(
        MESSAGES["welcome_back"].format(name=name),
        reply_markup=reply_markup
    )
    return MAIN_MENU

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /start 명령어 """
    user = update.effective_user
    chat_id = user.id
    
    existing_user = get_user_by_chat_id(chat_id)
    
    if existing_user:
        user_name = existing_user.get("성함", "알수없음")
        context.user_data['user_name'] = user_name
        return await show_main_menu(update, context)
    else:
        await update.message.reply_text(MESSAGES["welcome"], parse_mode="Markdown")
        return ASK_NAME

async def force_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await show_main_menu(update, context)

async def end_program(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 기능종료 버튼 처리 """
    await update.message.reply_text(
        "종료되었습니다. /start로 다시 시작하세요.",
        reply_markup=ReplyKeyboardRemove()
    )
    return ConversationHandler.END


# -----------------------------------------------------------
# [기능 1] 회원가입 프로세스
# -----------------------------------------------------------

async def receive_reg_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if len(name) < 2:
        await update.message.reply_text(MESSAGES["err_name"])
        return ASK_NAME
    context.user_data['reg_name'] = name
    await update.message.reply_text(MESSAGES["ask_phone"].format(name=name), parse_mode="Markdown")
    return ASK_PHONE

async def receive_reg_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    phone = update.message.text.strip()
    if not re.match(r'^010-\d{3,4}-\d{4}$', phone):
        await update.message.reply_text(MESSAGES["err_phone"])
        return ASK_PHONE
    context.user_data['reg_phone'] = phone
    await update.message.reply_text(MESSAGES["ask_code"], parse_mode="Markdown")
    return ASK_CODE

async def receive_reg_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    if "-" not in code or len(code) < 10:
         await update.message.reply_text(MESSAGES["err_code"])
         return ASK_CODE

    msg = await update.message.reply_text(MESSAGES["processing"])
    try:
        doc = get_db()
        sh_users = doc.worksheet("Users")
        
        sh_users.append_row([
            str(update.effective_user.id), 
            code, 
            context.user_data['reg_name'],
            context.user_data['reg_phone'], 
            "청년회", "이용자", "정상", 0, 
            str(datetime.now())
        ])
        
        resolve_homonyms(sh_users, context.user_data['reg_name'])
        
        final_user = get_user_by_chat_id(update.effective_user.id)
        final_name = final_user['성함']
        context.user_data['user_name'] = final_name

        await context.bot.edit_message_text(
            chat_id=update.effective_user.id, 
            message_id=msg.message_id,
            text=MESSAGES["reg_success"].format(
                name=final_name, 
                phone=context.user_data['reg_phone']
            ),
            parse_mode="Markdown"
        )
        return await show_main_menu(update, context)
    except Exception as e:
        await update.message.reply_text(MESSAGES["err_general"].format(error=e))
        return ConversationHandler.END


# -----------------------------------------------------------
# [기능 2] 문의하기 프로세스
# -----------------------------------------------------------

async def start_inquiry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        MESSAGES["inquiry_start"],
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )
    return INQUIRY

async def receive_inquiry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    user_name = context.user_data.get('user_name', '알수없음')
    user_id = update.effective_user.id
    
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=admin_id,
                text=f"📩 **[문의 도착]**\n👤 발신: {user_name} (ID: {user_id})\n📄 내용: {text}",
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"관리자 전송 실패: {e}")

    await update.message.reply_text(MESSAGES["inquiry_done"])
    return await show_main_menu(update, context)


# -----------------------------------------------------------
# [기능 3] 나의 예약 조회
# -----------------------------------------------------------

async def show_my_reservations(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_name = context.user_data.get('user_name')
    if not user_name:
        await update.message.reply_text("❌ 정보가 없습니다. /start로 다시 시작하세요.")
        return MAIN_MENU

    await update.message.reply_text("⏳ 예약 내역을 불러오는 중입니다...")
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()
        if len(rows) < 2:
            await update.message.reply_text("📭 예약 내역이 없습니다.")
            return MAIN_MENU
        
        header = rows[0]
        try:
            idx_date = header.index("날짜")
            idx_start = header.index("시작시간")
            idx_room = header.index("시설명")
            idx_name = header.index("예약자명")
            idx_status = header.index("상태")
        except:
            await update.message.reply_text("⚠️ DB 컬럼 오류")
            return MAIN_MENU

        my_res = [r for r in rows[1:] if len(r) > idx_name and r[idx_name] == user_name]
        
        if not my_res:
            await update.message.reply_text(f"📭 '{user_name}'님의 예약 내역이 없습니다.")
            return MAIN_MENU

        my_res.sort(key=lambda x: f"{x[idx_date]} {x[idx_start]}", reverse=True)
        
        msg_lines = [f"📂 **{user_name}님의 최근 예약**", "━━━━━━━━━━━━━━"]
        
        for item in my_res[:5]:
            status = item[idx_status]
            icon = "⏳" if status == "대기" else "✅" if status == "확정" else "🚫" if status == "취소" else "❓"
            line = f"{icon} {status} | {item[idx_date]} {item[idx_start]}\n🏠 {item[idx_room]}\n────────────────"
            msg_lines.append(line)
            
        await update.message.reply_text("\n".join(msg_lines), parse_mode="Markdown")

    except Exception as e:
        logger.error(f"조회 에러: {e}")
        await update.message.reply_text("🔥 조회 실패")
    return MAIN_MENU


# -----------------------------------------------------------
# [기능 4] 예약 프로세스 (30분 단위 설정 적용됨)
# -----------------------------------------------------------

async def start_reserve(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(MESSAGES["res_start"], reply_markup=ReplyKeyboardRemove(), parse_mode="Markdown")
    return RES_DATE

async def receive_res_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    try:
        input_date = datetime.strptime(text, "%Y-%m-%d").date()
        today = datetime.now().date()
        
        if input_date < today:
            await update.message.reply_text(MESSAGES["err_date_past"])
            return RES_DATE
        if input_date > today + timedelta(days=14):
            await update.message.reply_text(MESSAGES["err_date_limit"])
            return RES_DATE

        context.user_data['res_date'] = text
        await update.message.reply_text(MESSAGES["res_time"], parse_mode="Markdown")
        return RES_TIME
    except ValueError:
        await update.message.reply_text(MESSAGES["err_date_fmt"])
        return RES_DATE

async def receive_res_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """시작 시간 입력 처리"""
    text = update.message.text.strip()
    try:
        st = datetime.strptime(text, "%H:%M")
        
        # 30분 단위 체크
        if st.minute not in [0, 30]:
            await update.message.reply_text(MESSAGES["err_time_unit"])
            return RES_TIME
        
        context.user_data['res_start'] = st.strftime("%H:%M")
        
        # [변경] 종료 시간을 자동으로 정하지 않고, 사용자에게 물어봄
        await update.message.reply_text(MESSAGES["res_end_time"], parse_mode="Markdown")
        return RES_END_TIME
    except ValueError:
        await update.message.reply_text(MESSAGES["err_time_fmt"])
        return RES_TIME

async def receive_res_end_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 종료 시간 입력 받고 -> 방 선택 버튼 보여주기 (DB 연동) """
    text = update.message.text.strip()
    try:
        et = datetime.strptime(text, "%H:%M")
        st = datetime.strptime(context.user_data['res_start'], "%H:%M")
        
        if et.minute not in [0, 30]:
            await update.message.reply_text(MESSAGES["err_time_unit"])
            return RES_END_TIME
        
        if et <= st:
            await update.message.reply_text(MESSAGES["err_time_order"])
            return RES_END_TIME
            
        context.user_data['res_end'] = et.strftime("%H:%M")
        
        # [수정됨] DB에서 '정상'인 방만 가져오기
        room_list = get_available_rooms()
        
        if not room_list:
            await update.message.reply_text("❌ 현재 예약 가능한 방이 없습니다. (시스템 점검 중)")
            return ConversationHandler.END

        # 버튼 형식으로 변환 [[방1], [방2], [방3]]
        keyboard = [[r] for r in room_list]
        
        await update.message.reply_text(
            MESSAGES["res_room"],
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)
        )
        return RES_ROOM
    except ValueError:
        await update.message.reply_text(MESSAGES["err_time_fmt"])
        return RES_END_TIME

async def receive_res_room(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 방 선택 처리 (DB 검증) """
    room = update.message.text.strip()
    
    # [수정됨] 실제 DB에 있는 방인지(그리고 정상 상태인지) 재확인
    valid_rooms = get_available_rooms()
    
    if room not in valid_rooms:
        await update.message.reply_text("❌ 올바른 방 이름을 선택해주세요. (혹은 현재 셧다운 상태일 수 있습니다)")
        # 다시 선택하도록 버튼 다시 줌
        keyboard = [[r] for r in valid_rooms]
        await update.message.reply_text(
            "다시 선택해주세요:",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)
        )
        return RES_ROOM
    
    # 중복 체크
    if check_duplicate(context.user_data['res_date'], context.user_data['res_start'], context.user_data['res_end'], room):
        await update.message.reply_text(MESSAGES["err_room_full"])
        return RES_TIME # 시간부터 다시 고르게 함

    context.user_data['res_room'] = room
    my_name = context.user_data.get('user_name', '본인')
    await update.message.reply_text(
        MESSAGES["res_leader"].format(name=my_name),
        reply_markup=ReplyKeyboardMarkup([["네", "아니오"]], resize_keyboard=True, one_time_keyboard=True)
    )
    return RES_LEADER

async def receive_res_leader(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ans = update.message.text.strip()
    if ans == "네":
        context.user_data['res_leader'] = context.user_data.get('user_name')
        await update.message.reply_text(MESSAGES["res_guest"], reply_markup=ReplyKeyboardRemove())
        return RES_GUEST
    elif ans == "아니오":
        await update.message.reply_text(MESSAGES["res_leader_input"], reply_markup=ReplyKeyboardRemove())
        return RES_LEADER
    else:
        context.user_data['res_leader'] = ans
        await update.message.reply_text(MESSAGES["res_guest"])
        return RES_GUEST

async def receive_res_guest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['res_guest'] = update.message.text.strip()
    summary = MESSAGES["res_confirm"].format(
        date=context.user_data['res_date'], start=context.user_data['res_start'],
        end=context.user_data['res_end'], room=context.user_data['res_room'],
        leader=context.user_data['res_leader'], guest=context.user_data['res_guest']
    )
    await update.message.reply_text(summary, reply_markup=ReplyKeyboardMarkup([["예약확정", "취소"]], resize_keyboard=True, one_time_keyboard=True))
    return RES_CONFIRM

async def receive_res_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.text == "취소":
        await update.message.reply_text("취소되었습니다.", reply_markup=ReplyKeyboardRemove())
        return await show_main_menu(update, context)
        
    if update.message.text != "예약확정":
        return RES_CONFIRM

    msg = await update.message.reply_text("⏳ 예약 정보를 저장 중입니다...")
    try:
        sh_res = get_db().worksheet("Reservations")
        uid = f"{context.user_data['res_date'].replace('-','')}-{context.user_data['res_leader']}"
        
        sh_res.append_row([
            uid, "대기", context.user_data['res_date'],
            context.user_data['res_start'], context.user_data['res_end'],
            context.user_data['res_room'], context.user_data.get('user_name'),
            "010-0000-0000", context.user_data['res_leader'],
            context.user_data['res_guest'], str(datetime.now())
        ])
        
        await context.bot.edit_message_text(chat_id=update.effective_user.id, message_id=msg.message_id, text=MESSAGES["res_done"])
        return await show_main_menu(update, context)
    except Exception as e:
        logger.error(f"예약 저장 실패: {e}")
        await update.message.reply_text(f"🔥 저장 오류: {e}")
        return await show_main_menu(update, context)

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(MESSAGES["cancel"])
    return await show_main_menu(update, context)

# [handlers.py] 맨 아래 '관리자 모드' 전체를 이 코드로 교체하세요.

# -----------------------------------------------------------
# [기능 5] 관리자 모드 (Admin) - 기능 개선판
# -----------------------------------------------------------
from database import (
    get_db, get_user_by_chat_id, check_duplicate, resolve_homonyms,
    get_pending_reservations, update_reservation_status, get_chat_id_by_name,
    get_available_rooms, get_talent_list, get_statistics, get_all_chat_ids
    get_today_reservations # <- 이거 추가
)

async def admin_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        await update.message.reply_text("🚫 관리자 권한이 없습니다.")
        return ConversationHandler.END

    # [수정] '전체 공지 발송' 버튼 추가
    keyboard = [
        ["대기 예약 관리", "통계 조회"], 
        ["전체 공지 발송", "메인으로 돌아가기"]
    ]
    await update.message.reply_text(
        "👮‍♂️ **관리자 모드**입니다.\n원하시는 작업을 선택하세요.",
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
        parse_mode="Markdown"
    )
    return ADMIN_MENU

# [handlers.py] 적당한 위치(관리자 코드 위쪽 추천)에 추가

async def show_talent_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 재능자 명단 출력 (익명화 처리) """
    talents = get_talent_list()
    
    if not talents:
        await update.message.reply_text("📋 현재 등록된 재능자가 없습니다.")
        return MAIN_MENU
        
    # 분야별로 데이터 묶기 (예: 향수=[...], 타로=[...])
    grouped = {}
    for t in talents:
        # CSV 헤더명이 '분야'라고 가정 (파일 확인 필요)
        category = t.get("분야", "기타")
        if category not in grouped:
            grouped[category] = []
        grouped[category].append(t)
        
    msg_lines = ["🎨 **재능자 명단**", "━━━━━━━━━━━━━━"]
    
    for cat, people in grouped.items():
        msg_lines.append(f"\n【 {cat} 】")
        for p in people:
            # 이름 가져오기
            raw_name = str(p.get("이름", ""))
            
            # 익명화 로직 (홍길동 -> 홍O동)
            if len(raw_name) >= 2:
                safe_name = raw_name[0] + "O" + raw_name[2:]
            else:
                safe_name = raw_name
            
            day = p.get("요일", "-")
            time = p.get("시간", "-")
            
            msg_lines.append(f"• {safe_name} | {day} {time}")
            
    msg_lines.append("\n💡 재능 기부를 원하시면 관리자에게 문의하세요.")
    
    await update.message.reply_text("\n".join(msg_lines), parse_mode="Markdown")
    return MAIN_MENU

async def admin_check_pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 대기 중인 예약 목록 보여주기 (기간 지난 것 제외) """
    # '취소' 입력 시 메인 메뉴로 복귀 로직
    if update.message.text == "취소":
        return await admin_start(update, context)

    pending_list = get_pending_reservations()
    
    if not pending_list:
        await update.message.reply_text("✅ 현재 승인 대기 중인 예약이 없습니다.")
        return ADMIN_MENU

    msg = ["📋 **승인 대기 목록**", "────────────────"]
    context.user_data['pending_map'] = {}
    
    for idx, item in enumerate(pending_list):
        row = item['data']
        h = item['header']
        try:
            r_date = row[h.index("날짜")]
            r_start = row[h.index("시작시간")]
            r_room = row[h.index("시설명")]
            r_name = row[h.index("예약자명")]
            display_idx = idx + 1
            
            msg.append(f"**{display_idx}.** {r_date} {r_start} | {r_name} | {r_room}")
            context.user_data['pending_map'][str(display_idx)] = item
        except ValueError:
            continue
        
    msg.append("────────────────")
    msg.append("💡 **처리할 번호를 입력하세요.**")
    msg.append("(여러 개 처리는 쉼표로 구분: 예 `1, 3, 5`)")
    msg.append("\n*취소하려면 '취소' 입력*")
    
    await update.message.reply_text("\n".join(msg), parse_mode="Markdown")
    return ADMIN_PROCESS_RES

async def admin_process_res(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 관리자가 번호(들)를 입력했을 때 """
    text = update.message.text.strip()
    
    # [버그 수정] 목록에서 취소 누르면 확실하게 메뉴로 이동
    if text == "취소":
        return await admin_start(update, context)
        
    pending_map = context.user_data.get('pending_map', {})
    
    # 쉼표로 구분하여 숫자들 추출 (예: "1, 2" -> ["1", "2"])
    selected_indices = [x.strip() for x in text.split(",") if x.strip().isdigit()]
    
    if not selected_indices:
        await update.message.reply_text("❌ 올바른 번호를 입력해주세요. (예: 1, 3)")
        return ADMIN_PROCESS_RES
        
    # 유효한 번호인지 확인하고 타겟 리스트 생성
    target_rows = []
    target_names = []
    
    for idx in selected_indices:
        if idx in pending_map:
            item = pending_map[idx]
            target_rows.append(item)
            # 정보 추출
            h = item['header']
            r_name = item['data'][h.index("예약자명")]
            r_date = item['data'][h.index("날짜")]
            target_names.append(f"- {r_name} ({r_date})")
            
    if not target_rows:
        await update.message.reply_text("❌ 선택한 번호에 해당하는 예약이 없습니다.")
        return ADMIN_PROCESS_RES
    
    # 처리할 대상 저장
    context.user_data['target_rows'] = target_rows
    
    msg = "📋 **선택된 예약 목록**\n" + "\n".join(target_names)
    msg += f"\n\n총 {len(target_rows)}건을 어떻게 처리하시겠습니까?"
    
    keyboard = [["확정 (승인)", "거절 (반려)"], ["취소"]]
    await update.message.reply_text(
        msg,
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True),
        parse_mode="Markdown"
    )
    return ADMIN_PROCESS_RES

async def admin_execute_res(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 최종 확정/거절 실행 및 알림 발송 """
    choice = update.message.text
    target_rows = context.user_data.get('target_rows', [])
    
    # [버그 수정] 처리 단계에서 취소 시 목록 보기로 이동
    if choice == "취소":
        return await admin_check_pending(update, context)
        
    if "확정" in choice:
        new_status = "확정"
        action_msg = "✅ 승인되었습니다."
    elif "거절" in choice:
        new_status = "거절"
        action_msg = "🚫 반려되었습니다."
    else:
        await update.message.reply_text("올바른 버튼을 눌러주세요.")
        return ADMIN_PROCESS_RES
        
    success_count = 0
    fail_count = 0
    
    await update.message.reply_text("⏳ 처리 중입니다... 잠시만 기다려주세요.")
    
    for item in target_rows:
        row_num = item['row_num']
        row_data = item['data']
        header = item['header']
        
        # 1. DB 업데이트
        if update_reservation_status(row_num, new_status):
            success_count += 1
            
            # 2. 이용자에게 알림 발송 (확정일 때만, 혹은 거절도 포함 가능)
            try:
                user_name = row_data[header.index("예약자명")]
                res_date = row_data[header.index("날짜")]
                res_time = row_data[header.index("시작시간")]
                res_room = row_data[header.index("시설명")]
                
                user_chat_id = get_chat_id_by_name(user_name)
                
                if user_chat_id:
                    notify_msg = (
                        f"🔔 **[예약 알림]**\n\n"
                        f"신청하신 예약이 **{new_status}** 되었습니다.\n"
                        f"📅 {res_date} {res_time}\n"
                        f"🏠 {res_room}"
                    )
                    await context.bot.send_message(chat_id=user_chat_id, text=notify_msg, parse_mode="Markdown")
            except Exception as e:
                logger.error(f"알림 발송 실패 ({user_name}): {e}")
        else:
            fail_count += 1
            
    # 최종 결과 보고
    result_msg = f"결과: 성공 {success_count}건 / 실패 {fail_count}건\n모두 {action_msg}"
    await update.message.reply_text(result_msg)
    
    # 다시 목록으로 돌아감
    return await admin_check_pending(update, context)

# [handlers.py] 맨 아래에 추가

# -----------------------------------------------------------
# [기능 7] 자동 알림 시스템 (JobQueue)
# -----------------------------------------------------------

async def check_alarms(context: ContextTypes.DEFAULT_TYPE):
    """ 
    1분마다 실행되며 예약 시간을 체크합니다.
    1. 시작 30분 전 -> 리마인드 알림
    2. 종료 30분 후 -> 방정리 확인 알림
    """
    today_res = get_today_reservations()
    if not today_res:
        return # 오늘 예약 없으면 패스

    now = datetime.now()
    
    for item in today_res:
        row = item['data']
        h = item['header']
        
        # 데이터 추출
        r_name = row[h.index("예약자명")]
        r_room = row[h.index("시설명")]
        r_start = row[h.index("시작시간")] # "14:00"
        r_end = row[h.index("종료시간")]   # "16:00"
        
        # 시간 객체로 변환 (오늘 날짜 + 시간)
        start_dt = datetime.strptime(f"{now.date()} {r_start}", "%Y-%m-%d %H:%M")
        end_dt = datetime.strptime(f"{now.date()} {r_end}", "%Y-%m-%d %H:%M")
        
        # ChatID 찾기
        chat_id = get_chat_id_by_name(r_name)
        if not chat_id: continue # ChatID 못 찾으면 패스
        
        # --- [1] 시작 30분 전 알림 ---
        # (현재 시간이 시작 30분 전 ~ 29분 전 사이일 때 발송)
        time_diff_start = start_dt - now
        if timedelta(minutes=29) <= time_diff_start <= timedelta(minutes=30):
            msg = (
                f"⏰ **[예약 리마인드]**\n\n"
                f"{r_name}님, 잠시 후 30분 뒤에 예약이 시작됩니다.\n"
                f"🏠 장소: {r_room}\n"
                f"⌚ 시간: {r_start} ~ {r_end}"
            )
            try:
                await context.bot.send_message(chat_id=chat_id, text=msg, parse_mode="Markdown")
                logger.info(f"리마인드 발송 완료: {r_name}")
            except Exception as e:
                logger.error(f"메시지 전송 실패: {e}")

        # --- [2] 종료 30분 후 방정리 알림 ---
        # (현재 시간이 종료 30분 후 ~ 31분 후 사이일 때 발송)
        time_diff_end = now - end_dt
        if timedelta(minutes=30) <= time_diff_end <= timedelta(minutes=31):
            msg = (
                f"🧹 **[방정리 확인]**\n\n"
                f"{r_name}님, {r_room} 이용은 잘 하셨나요?\n"
                f"다음 사용자를 위해 **정리정돈, 소등, 냉난방기 OFF** 부탁드립니다."
            )
            try:
                await context.bot.send_message(chat_id=chat_id, text=msg, parse_mode="Markdown")
                logger.info(f"방정리 알림 발송 완료: {r_name}")
            except Exception as e:
                logger.error(f"메시지 전송 실패: {e}")

async def ask_stats_year(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 연도 입력 요청 """
    await update.message.reply_text(
        "📊 조회할 **연도(Year)**를 입력하세요.\n(예: 2026)",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )
    return ADMIN_STATS

async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 통계 결과 출력 """
    year = update.message.text.strip()
    
    if not re.match(r"^\d{4}$", year):
        await update.message.reply_text("❌ 올바른 연도를 입력해주세요 (예: 2026)")
        return ADMIN_STATS
        
    await update.message.reply_text(f"⏳ {year}년 데이터를 분석 중입니다...")
    
    stats = get_statistics(year)
    if not stats:
        await update.message.reply_text("데이터가 없거나 오류가 발생했습니다.")
        return await admin_start(update, context)
        
    # 메시지 생성
    msg = [f"📊 **{year}년 이용 통계**", "━━━━━━━━━━━━━━"]
    
    total_year = 0
    for m in range(1, 13):
        key = f"{m}월"
        data = stats[key]
        if data["총계"] == 0: continue # 데이터 없는 달은 생략
        
        total_year += data["총계"]
        line = f"**[{key}]** 총 {data['총계']}건"
        line += f" (🌞{data['해돋이방']} / ⭐{data['별빛방']} / 🌙{data['달빛방']})"
        msg.append(line)
        
    msg.append("━━━━━━━━━━━━━━")
    msg.append(f"🏆 **연간 총 예약: {total_year}건**")
    
    await update.message.reply_text("\n".join(msg), parse_mode="Markdown")
    return await admin_start(update, context)

# [handlers.py] 맨 아래에 추가

async def ask_notice_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 공지 내용 입력 요청 """
    await update.message.reply_text(
        "📢 **전체 공지 발송**\n\n"
        "등록된 모든 이용자에게 보낼 메시지를 입력하세요.\n"
        "(취소하려면 '취소' 입력)",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )
    return ADMIN_NOTICE

async def send_notice_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ 실제 메시지 전송 (비동기 루프) """
    text = update.message.text
    if text == "취소":
        return await admin_start(update, context)
        
    # 전체 유저 ID 가져오기
    target_ids = get_all_chat_ids()
    
    if not target_ids:
        await update.message.reply_text("❌ 발송 대상이 없습니다.")
        return await admin_start(update, context)
        
    await update.message.reply_text(f"🚀 총 {len(target_ids)}명에게 발송을 시작합니다... (잠시만 기다려주세요)")
    
    success_cnt = 0
    fail_cnt = 0
    
    # 공지 메시지 포맷팅
    notice_msg = f"📢 **[청년회 공지]**\n\n{text}"
    
    for cid in target_ids:
        try:
            await context.bot.send_message(chat_id=cid, text=notice_msg, parse_mode="Markdown")
            success_cnt += 1
        except Exception as e:
            # 사용자가 봇을 차단했거나 탈퇴한 경우 실패함
            fail_cnt += 1
            
    await update.message.reply_text(
        f"✅ **발송 완료**\n\n"
        f"성공: {success_cnt}명\n"
        f"실패: {fail_cnt}명 (차단/탈퇴 등)",
        parse_mode="Markdown"
    )
    return await admin_start(update, context)

# [handlers.py] 맨 아래에 추가

# -----------------------------------------------------------
# [기능 8] 에러 리포팅 (시스템 안전장치)
# -----------------------------------------------------------
import traceback
import html

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    봇에서 에러가 발생하면 로그를 남기고 관리자에게 알림을 보냅니다.
    """
    logger.error("🔥 예외 발생:", exc_info=context.error)

    # 에러 내용을 문자열로 변환
    tb_list = traceback.format_exception(None, context.error, context.error.__traceback__)
    tb_string = "".join(tb_list)
    
    # 메시지 내용 구성
    error_message = (
        f"🚨 **[시스템 에러 발생]**\n\n"
        f"봇 실행 중 문제가 발생했습니다.\n"
        f"```\n{tb_string[-3000:]}\n```" # 너무 길면 뒤쪽 3000자만 보냄
    )

    # 모든 관리자에게 에러 전송
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(chat_id=admin_id, text=error_message, parse_mode="Markdown")
        except Exception as e:
            logger.error(f"관리자에게 에러 알림 실패: {e}")