import gspread
import re
from datetime import datetime, timedelta
from config import SHEET_NAME, logger

# --- DB 연결 함수 ---
def get_db():
    """구글 시트 문서를 엽니다."""
    try:
        gc = gspread.service_account(filename='service_account.json')
        return gc.open(SHEET_NAME)
    except Exception as e:
        logger.error(f"구글 시트 연결 실패: {e}")
        raise e

# --- 유저 조회 함수 ---
def get_user_by_chat_id(chat_id):
    """
    ChatID(텔레그램 고유 ID)로 등록된 유저인지 확인합니다.
    Users 시트에서 검색합니다.
    """
    try:
        sh = get_db().worksheet("Users")
        records = sh.get_all_records()
        for row in records:
            if str(row.get("ChatID")) == str(chat_id):
                return row
    except Exception as e:
        logger.error(f"유저 조회 실패: {e}")
        return None
    return None

# --- 중복 예약 체크 함수 ---
def check_duplicate(date_str, start_time, end_time, room):
    """
    중복 예약을 확인하는 핵심 로직입니다.
    기존 예약들의 시간과 겹치는지 계산합니다.
    """
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()
        
        # 헤더만 있고 데이터가 없으면 중복 없음
        if len(rows) < 2: return False

        header = rows[0]
        try:
            # 컬럼 위치를 이름으로 찾습니다 (안전장치)
            idx_status = header.index("상태")
            idx_date = header.index("날짜")
            idx_start = header.index("시작시간")
            idx_end = header.index("종료시간")
            idx_room = header.index("시설명")
        except ValueError:
            # 필수 컬럼이 없으면 체크 불가능하므로 패스
            return False

        # 비교 대상(신규 예약) 시간 객체 만들기
        new_start = datetime.strptime(f"{date_str} {start_time}", "%Y-%m-%d %H:%M")
        new_end = datetime.strptime(f"{date_str} {end_time}", "%Y-%m-%d %H:%M")

        for row in rows[1:]:
            # 데이터가 불완전한 행은 건너뜀
            if len(row) <= idx_room: continue
            
            # '취소' 상태인 예약은 겹쳐도 상관없음
            if row[idx_status] == "취소": continue
            
            # 날짜나 방이 다르면 상관없음
            if row[idx_date] != date_str or row[idx_room] != room: continue

            # 기존 예약 시간 객체 만들기
            try:
                ex_start = datetime.strptime(f"{date_str} {row[idx_start]}", "%Y-%m-%d %H:%M")
                ex_end = datetime.strptime(f"{date_str} {row[idx_end]}", "%Y-%m-%d %H:%M")
            except ValueError:
                continue

            # [시간 겹침 공식]
            # (기존 시작 < 신규 종료) AND (기존 종료 > 신규 시작)
            if ex_start < new_end and ex_end > new_start:
                return True # 겹침 발생!

        return False # 겹치는 게 없음
    except Exception as e:
        logger.error(f"중복 체크 에러: {e}")
        return False

# --- 동명이인 처리 함수 ---
def resolve_homonyms(sheet, raw_name):
    """
    동명이인 처리 로직 (이름 뒤에 A, B 붙이기)
    1. 같은 이름을 가진 사람들을 모두 찾음
    2. 고유번호(생일) 순으로 정렬
    3. 순서대로 A, B, C... 부여
    """
    rows = sheet.get_all_values()
    if not rows: return
    
    header = rows[0]
    data = rows[1:]

    try:
        idx_name = header.index("성함")
        idx_code = header.index("고유번호")
    except ValueError:
        return

    # 정규식: 이름 뒤에 (알파벳 한 글자)가 있거나 없는 패턴
    pattern = re.compile(f"^{re.escape(raw_name)}([A-Z])?$")
    
    target_indices = []
    for i, row in enumerate(data):
        if i >= len(data): break
        val = row[idx_name] if len(row) > idx_name else ""
        if pattern.match(val):
            target_indices.append(i)

    # 같은 이름이 없으면 종료
    if not target_indices: return

    # 정렬용 데이터 수집
    targets = []
    for i in target_indices:
        code = data[i][idx_code] if len(data[i]) > idx_code else "0"
        # 123456-1234567 에서 앞자리만 추출하여 숫자로 변환
        prefix_str = code.split("-")[0]
        prefix = int(prefix_str) if prefix_str.isdigit() else 99999999
        
        targets.append({
            "idx": i,
            "prefix": prefix,
            "row_num": i + 2 # 헤더가 1줄 있으므로 +2
        })

    # 고유번호 오름차순 정렬 (나이 많은 순서 or 번호 빠른 순서)
    targets.sort(key=lambda x: x["prefix"])
    
    suffix_list = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    
    # 이름 업데이트 실행
    for rank, item in enumerate(targets):
        if len(targets) == 1:
            # 동명이인이 없으면 원래 이름 그대로
            new_name = raw_name
        else:
            # 2명 이상이면 A, B, C... 붙임
            char = suffix_list[rank] if rank < len(suffix_list) else "Z"
            new_name = raw_name + char
            
        sheet.update_cell(item["row_num"], idx_name + 1, new_name)

# --- [관리자용] 대기 중인 예약 가져오기 (날짜 지난 것 제외) ---
def get_pending_reservations():
    """
    상태가 '대기'이고, 날짜가 오늘 포함 미래인 예약만 가져옵니다.
    (지난 예약은 자동으로 목록에서 숨김)
    """
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()
        
        if len(rows) < 2: return []
        
        header = rows[0]
        try:
            idx_status = header.index("상태")
            idx_date = header.index("날짜")
        except ValueError:
            return []
        
        today_str = datetime.now().strftime("%Y-%m-%d")
        
        pending_list = []
        for i, row in enumerate(rows[1:]):
            # 1. 상태가 '대기'인지 확인
            if len(row) <= idx_status or row[idx_status] != "대기":
                continue
            
            # 2. 날짜가 지났는지 확인 (지난 예약은 무시)
            res_date = row[idx_date]
            if res_date < today_str:
                continue

            pending_list.append({
                "row_num": i + 2, # 1행은 헤더, 0부터 시작하므로 +2
                "data": row,
                "header": header
            })
        return pending_list
    except Exception as e:
        logger.error(f"대기 예약 조회 실패: {e}")
        return []

# --- [관리자용] 예약 상태 업데이트 ---
def update_reservation_status(row_num, new_status):
    """특정 행의 예약 상태를 변경합니다"""
    try:
        sh = get_db().worksheet("Reservations")
        header = sh.row_values(1)
        col_idx = header.index("상태") + 1
        sh.update_cell(row_num, col_idx, new_status)
        return True
    except Exception as e:
        logger.error(f"상태 업데이트 실패: {e}")
        return False

# --- [관리자용/알림용] 이름으로 ChatID 찾기 ---
def get_chat_id_by_name(user_name):
    """예약자 이름을 통해 Users 시트에서 ChatID를 찾습니다."""
    try:
        sh = get_db().worksheet("Users")
        rows = sh.get_all_records()
        for row in rows:
            # 이름이 포함되어 있거나 같으면 (동명이인 처리된 이름 고려)
            if str(row.get("성함")) == user_name:
                return str(row.get("ChatID"))
    except Exception as e:
        logger.error(f"ChatID 조회 실패: {e}")
    return None

# [database.py] 맨 아래에 추가

# --- [시설 관리] 이용 가능한 방 목록 가져오기 ---
def get_available_rooms():
    """
    Rooms 시트에서 '운영 상태'가 '정상'인 시설명만 리스트로 반환합니다.
    """
    try:
        sh = get_db().worksheet("Rooms")
        rows = sh.get_all_values()
        
        if len(rows) < 2: return []
        
        header = rows[0]
        try:
            idx_name = header.index("시설명")
            idx_status = header.index("운영 상태") # CSV 헤더 확인 필요 ('상태' or '운영 상태')
        except ValueError:
            # 헤더를 못 찾으면 기본값 반환 (안전장치)
            return ["해돋이방", "별빛방", "달빛방"]
            
        available_rooms = []
        for row in rows[1:]:
            if len(row) > idx_status and row[idx_status] == "정상":
                available_rooms.append(row[idx_name])
                
        return available_rooms
    except Exception as e:
        logger.error(f"방 목록 조회 실패: {e}")
        # 에러 나면 기본값이라도 반환
        return ["해돋이방", "별빛방", "달빛방"]
    
    # [database.py] 맨 아래에 추가

# --- [재능자] 명단 가져오기 ---
def get_talent_list():
    """
    Talents 시트의 모든 데이터를 가져옵니다.
    """
    try:
        sh = get_db().worksheet("Talents")
        # 헤더를 포함한 딕셔너리 리스트로 반환
        rows = sh.get_all_records()
        return rows
    except Exception as e:
        logger.error(f"재능자 조회 실패: {e}")
        return []

# --- [자동화] 오늘 날짜의 '확정'된 예약만 가져오기 ---
def get_today_reservations():
    """
    오늘 날짜(YYYY-MM-DD)와 일치하고, 상태가 '확정'인 예약만 가져옵니다.
    알림 발송용입니다.
    """
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()
        
        if len(rows) < 2: return []
        
        header = rows[0]
        today_str = datetime.now().strftime("%Y-%m-%d")
        
        try:
            idx_date = header.index("날짜")
            idx_status = header.index("상태")
        except ValueError:
            return []
            
        today_list = []
        for i, row in enumerate(rows[1:]):
            # 날짜가 오늘이고 + 상태가 확정인 것만
            if row[idx_date] == today_str and row[idx_status] == "확정":
                today_list.append({
                    "row_num": i + 2,
                    "data": row,
                    "header": header
                })
        return today_list
    except Exception as e:
        logger.error(f"오늘 예약 조회 실패: {e}")
        return []

# --- [이용자] 현재 예약 정보 가져오기 ---
def get_user_current_reservation(user_name):
    """
    특정 사용자의 오늘 예약 중 현재 진행 중이거나 앞으로 예정된 예약을 반환합니다.
    """
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()

        if len(rows) < 2:
            return []

        header = rows[0]
        try:
            idx_date = header.index("날짜")
            idx_start = header.index("시작시간")
            idx_end = header.index("종료시간")
            idx_name = header.index("예약자명")
            idx_status = header.index("상태")
        except ValueError:
            return []

        today_str = datetime.now().strftime("%Y-%m-%d")
        now = datetime.now()

        results = []
        for row in rows[1:]:
            if len(row) <= idx_name or row[idx_name] != user_name:
                continue
            if row[idx_status] == "취소":
                continue
            if row[idx_date] != today_str:
                continue

            try:
                start_dt = datetime.strptime(
                    f"{row[idx_date]} {row[idx_start]}",
                    "%Y-%m-%d %H:%M"
                )
                end_dt = datetime.strptime(
                    f"{row[idx_date]} {row[idx_end]}",
                    "%Y-%m-%d %H:%M"
                )
            except ValueError:
                continue

            if end_dt >= now:
                results.append(row)

        return results
    except Exception as e:
        logger.error(f"현재 예약 조회 실패: {e}")
        return []

# --- [이용자] 종료된 예약 여부 확인 ---
def check_finished_reservation(user_name):
    """
    사용자의 예약 중 종료 시간이 지난 항목이 있는지 확인합니다.
    """
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()

        if len(rows) < 2:
            return False

        header = rows[0]
        try:
            idx_date = header.index("날짜")
            idx_end = header.index("종료시간")
            idx_name = header.index("예약자명")
            idx_status = header.index("상태")
        except ValueError:
            return False

        now = datetime.now()
        for row in rows[1:]:
            if len(row) <= idx_name or row[idx_name] != user_name:
                continue
            if row[idx_status] in {"취소", "거절"}:
                continue

            try:
                end_dt = datetime.strptime(
                    f"{row[idx_date]} {row[idx_end]}",
                    "%Y-%m-%d %H:%M"
                )
            except ValueError:
                continue

            if end_dt <= now:
                return True
        return False
    except Exception as e:
        logger.error(f"종료 예약 확인 실패: {e}")
        return False

# --- [자동 청소] 날짜 지난 대기 예약 삭제 ---
def clean_expired_reservations():
    """
    상태가 '대기'이고 예약 날짜가 지난 항목을 삭제합니다.
    반환: 삭제된 행 수
    """
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()

        if len(rows) < 2:
            return 0

        header = rows[0]
        try:
            idx_status = header.index("상태")
            idx_date = header.index("날짜")
        except ValueError:
            return 0

        today_str = datetime.now().strftime("%Y-%m-%d")
        delete_rows = []

        for i, row in enumerate(rows[1:], start=2):
            if len(row) <= idx_status:
                continue
            if row[idx_status] != "대기":
                continue
            if row[idx_date] < today_str:
                delete_rows.append(i)

        for row_num in reversed(delete_rows):
            sh.delete_rows(row_num)

        return len(delete_rows)
    except Exception as e:
        logger.error(f"지난 대기 예약 삭제 실패: {e}")
        return 0
    
# [database.py] 맨 아래에 추가

# --- [통계] 연도별/월별 통계 산출 ---
def get_statistics(year):
    """
    입력받은 연도(ex: '2026')의 월별 예약 현황을 집계합니다.
    반환값: { "1월": {"총계": 10, "해돋이방": 5, ...}, "2월": ... }
    """
    try:
        sh = get_db().worksheet("Reservations")
        rows = sh.get_all_values()
        
        if len(rows) < 2: return {}
        
        header = rows[0]
        try:
            idx_date = header.index("날짜")
            idx_room = header.index("시설명")
            idx_status = header.index("상태")
        except ValueError:
            return {}
            
        stats = {}
        # 1월~12월 초기화
        for m in range(1, 13):
            stats[f"{m}월"] = {"총계": 0, "해돋이방": 0, "별빛방": 0, "달빛방": 0}
            
        for row in rows[1:]:
            # 날짜 파싱 (YYYY-MM-DD)
            date_str = row[idx_date]
            if not date_str.startswith(year): continue # 해당 연도가 아니면 패스
            if row[idx_status] != "확정": continue     # '확정'된 예약만 집계
            
            try:
                dt = datetime.strptime(date_str, "%Y-%m-%d")
                month_key = f"{dt.month}월"
                room_name = row[idx_room]
                
                # 카운트 증가
                if month_key in stats:
                    stats[month_key]["총계"] += 1
                    if room_name in stats[month_key]:
                        stats[month_key][room_name] += 1
            except:
                continue
                
        return stats
    except Exception as e:
        logger.error(f"통계 산출 실패: {e}")
        return {}
    
# [database.py] 맨 아래에 추가

# --- [공지] 전체 유저 ChatID 가져오기 ---
def get_all_chat_ids():
    """
    Users 시트에 등록된 모든 사용자의 ChatID를 리스트로 반환합니다.
    """
    try:
        sh = get_db().worksheet("Users")
        # 전체 데이터 가져옴
        rows = sh.get_all_records()
        
        chat_ids = []
        for row in rows:
            cid = str(row.get("ChatID"))
            # ChatID가 있고 숫자 형태인 경우만 수집
            if cid and cid.isdigit():
                chat_ids.append(cid)
        
        # 중복 제거 (혹시 모를 중복 방지)
        return list(set(chat_ids))
    except Exception as e:
        logger.error(f"ChatID 전체 조회 실패: {e}")
        return []
