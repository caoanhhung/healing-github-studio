import os
import re
import ast
import time
import json
import math
import random
import requests
import gspread
import streamlit as st
from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from google import genai

# --- CẤU HÌNH TRANG ---
st.set_page_config(
    page_title="Cao Anh Hùng Healing — Content Studio",
    page_icon="🌿",
    layout="wide",
)

BRAND_PROMPT = """
Bạn là Cao Anh Hùng — người sáng tạo nội dung về chữa lành, chánh niệm (mindfulness), tâm lý học ứng dụng và triết lý khắc kỷ (Stoicism).
Giọng văn: Ấm áp, chân thành, sâu sắc, mộc mạc, gần gũi đời thường, không giáo điều hay sáo rỗng, giúp người đọc chậm lại và tìm thấy sự bình yên nội tâm.
"""

CONTENT_PILLARS = {
    "Trục 1: Mệt mỏi số & Tái tạo năng lượng": "Tập trung vào giải độc màn hình, thoát khỏi sự quá tải thông tin, mạng xã hội, giấc ngủ sâu và sự nghỉ ngơi thực sự cho tâm trí.",
    "Trục 2: Chánh niệm giữa áp lực công việc": "Tập trung vào sự bình tĩnh nơi công sở, buông bỏ chủ nghĩa cầu toàn, làm việc tỉnh thức và không đánh mất mình trong guồng quay KPI.",
    "Trục 3: Triết lý Khắc kỷ (Stoicism) đời thường": "Tập trung vào phân biệt điều kiểm soát được và không kiểm soát được, đối diện nghịch cảnh điềm tĩnh và rèn luyện nội lực vững vàng.",
    "Trục 4: Kết nối sâu sắc với bản thân & người thân": "Tập trung vào lắng nghe nội tâm, chữa lành đứa trẻ bên trong, hiện diện trọn vẹn bên gia đình và thiết lập ranh giới lành mạnh.",
}


def get_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


# --- GỌI GEMINI THÔNG MINH (TỰ ĐỘNG RETRY & FALLBACK KHI GẶP LỖI 503/404/429) ---
def call_gemini_with_fallback(prompt: str) -> str:
    api_key = get_secret("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)
    models_to_try = ["gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-pro"]
    last_error = None

    for model_name in models_to_try:
        for attempt in range(3):
            try:
                res = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                return res.text
            except Exception as e:
                last_error = e
                err_str = str(e)
                if any(code in err_str for code in ["503", "UNAVAILABLE", "429", "404", "NOT_FOUND"]):
                    time.sleep(2 * (attempt + 1))
                    continue
                raise e

    raise last_error


# --- BÓC TÁCH & TỰ SỬA JSON ĐA TẦNG ---
def _parse_json_safe(raw_text: str):
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
    if cleaned.endswith("```"):
        cleaned = cleaned.rsplit("```", 1)[0]
    cleaned = cleaned.strip()

    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end != -1:
        cleaned = cleaned[start : end + 1]

    cleaned = re.sub(r",\s*([\]}])", r"\1", cleaned)

    try:
        return json.loads(cleaned, strict=False)
    except Exception:
        return ast.literal_eval(cleaned)


def _generate_json_with_retry(prompt: str, max_retries: int = 3):
    last_err = None
    for attempt in range(max_retries):
        try:
            raw = call_gemini_with_fallback(prompt)
            data = _parse_json_safe(raw)
            if isinstance(data, list) and len(data) > 0:
                return data
        except Exception as e:
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    raise last_err


# --- KHÓA BẢO MẬT GIAO DIỆN ---
app_password = get_secret("APP_PASSWORD")
if app_password:
    if not st.session_state.get("authenticated", False):
        st.title("🔒 Cao Anh Hùng Healing Studio")
        pwd = st.text_input("Nhập mật khẩu truy cập:", type="password")
        if st.button("Đăng nhập"):
            if pwd == app_password:
                st.session_state["authenticated"] = True
                st.rerun()
            else:
                st.error("Sai mật khẩu!")
        st.stop()


# --- KẾT NỐI GOOGLE SHEETS ---
def get_gsheet():
    creds_raw = get_secret("GOOGLE_CREDENTIALS_JSON")
    if not creds_raw:
        raise ValueError("Chưa cấu hình GOOGLE_CREDENTIALS_JSON trong Secrets.")
    creds_dict = json.loads(creds_raw, strict=False)
    if "private_key" in creds_dict:
        creds_dict["private_key"] = creds_dict["private_key"].replace("\\n", "\n")
    client = gspread.service_account_from_dict(creds_dict)
    sheet_id = get_secret("GOOGLE_SHEET_ID")
    return client.open_by_key(sheet_id).sheet1


# --- TỰ ĐỘNG LẤY NGÀY TRỐNG TIẾP THEO TỪ GOOGLE SHEETS ---
def get_next_available_date() -> date:
    sheet = get_gsheet()
    all_rows = sheet.get_all_values()
    max_date = date.today() - timedelta(days=1)

    for row in all_rows[1:]:
        if len(row) > 1 and row[1].strip():
            try:
                d = datetime.strptime(row[1].strip(), "%Y-%m-%d").date()
                if d > max_date:
                    max_date = d
            except ValueError:
                continue

    return max_date + timedelta(days=1)


# --- TÌM ẢNH UNSPLASH (CÓ FALLBACK CHỐNG NGHẼN RATE LIMIT) ---
def search_unsplash_image(keyword: str) -> str:
    access_key = get_secret("UNSPLASH_ACCESS_KEY") or get_secret("UNSPLASH_API_KEY")
    if not access_key:
        return ""
    for q in [keyword, "peaceful nature sunlight"]:
        try:
            url = "[https://api.unsplash.com/photos/random](https://api.unsplash.com/photos/random)"
            params = {
                "query": q or "peaceful nature sunlight",
                "orientation": "landscape",
                "client_id": access_key,
            }
            res = requests.get(url, params=params, timeout=10)
            if res.status_code == 200:
                return res.json().get("urls", {}).get("regular", "")
            if res.status_code == 403:
                seed = abs(hash(f"{keyword}_{time.time()}")) % 1000
                return f"[https://picsum.photos/seed/](https://picsum.photos/seed/){seed}/1200/800"
        except Exception:
            pass
    return ""


def attach_images_parallel(posts: list):
    with ThreadPoolExecutor(max_workers=2) as executor:
        keywords = [p.get("image_keyword", "nature peace") for p in posts]
        urls = list(executor.map(search_unsplash_image, keywords))
        for p, url in zip(posts, urls):
            p["image_url"] = url


# --- GỢI Ý CHỦ ĐỀ THEO TRỤC NỘI DUNG ---
def suggest_trending_topics(pillar_name: str, pillar_desc: str, count: int = 5):
    today_str = date.today().strftime("%d/%m/%Y")
    num_ideas = max(5, count)
    prompt = f"""
    Hôm nay là ngày {today_str}. Hãy đóng vai chuyên gia tâm lý và người sáng tạo nội dung chánh niệm cho thương hiệu 'Cao Anh Hùng Healing'.
    Hãy đề xuất {num_ideas} ý tưởng chủ đề bài viết sâu sắc, chạm cảm xúc, BÁM SÁT định hướng sau:
    - Trục nội dung: {pillar_name}
    - Trọng tâm khai thác: {pillar_desc}

    Yêu cầu: Mỗi chủ đề viết thành một câu gợi mở ngắn gọn, giàu chất thơ (10-18 từ), không đánh số thứ tự, trả về đúng {num_ideas} dòng.
    """
    try:
        raw_text = call_gemini_with_fallback(prompt)
        lines = [
            line.strip().lstrip("-•*1234567890. ")
            for line in raw_text.strip().splitlines()
            if line.strip()
        ]
        return lines[:num_ideas]
    except Exception as e:
        st.error(f"Không thể lấy gợi ý lúc này: {e}")
        return []


# --- TẠO NỘI DUNG TÁCH RIÊNG FACEBOOK & SUBSTACK ---
def generate_posts(topic: str, pillar_name: str, num_posts: int, progress_cb=None):
    all_paired = []
    chunk_size = 2
    remaining = num_posts
    day_counter = 0

    while remaining > 0:
        batch_n = min(chunk_size, remaining)

        if progress_cb:
            progress_cb(
                f"✍️ [{pillar_name.split(':')[0]}] Đang viết {batch_n} bài Facebook (cặp {day_counter + 1}–{day_counter + batch_n}/{num_posts})...",
                batch_n * 0.35,
            )

        fb_prompt = f"""
        {BRAND_PROMPT}
        Trục nội dung định hướng: {pillar_name}
        Chủ đề gốc: {topic}
        Hãy viết CHÍNH XÁC {batch_n} bài đăng Facebook (mỗi bài khai thác một góc nhìn hoặc một chủ đề con khác nhau).
        Yêu cầu:
        - Độ dài mỗi bài: 180 - 250 chữ, chia 3-4 đoạn ngắn dễ đọc trên điện thoại.
        - Kết thúc bằng 1 câu hỏi nhẹ nhàng gợi mở tương tác.
        - BẮT BUỘC trả về CHỈ một mảng JSON hợp lệ (tên thuộc tính và chuỗi dùng dấu ngoặc kép chuẩn JSON, không thêm lời dẫn) gồm {batch_n} phần tử theo cấu trúc:
          [{{"platform": "Facebook", "title": "Tiêu đề ngắn gọn", "hook": "Câu mở đầu chạm cảm xúc", "content": "Nội dung bài Facebook", "tags": "#CaoAnhHungHealing #ChuaLanh #ChanhNiem", "image_keyword": "2-3 từ khóa tiếng Anh tìm ảnh thiên nhiên"}}]
        """
        fb_posts = _generate_json_with_retry(fb_prompt)

        if progress_cb:
            progress_cb(
                f"📖 [{pillar_name.split(':')[0]}] Đang viết {batch_n} bài luận chuyên sâu Substack 800–1.100 chữ (cặp {day_counter + 1}–{day_counter + batch_n}/{num_posts})...",
                batch_n * 0.65,
            )

        sub_prompt = f"""
        {BRAND_PROMPT}
        Trục nội dung định hướng: {pillar_name}
        Chủ đề gốc: {topic}
        Hãy viết CHÍNH XÁC {batch_n} bài bản tin chuyên sâu cho Substack (mỗi bài khai thác một khía cạnh hoặc một chủ đề con khác nhau).
        Yêu cầu BẮT BUỘC về độ dài và cấu trúc cho MỖI bài:
        - Độ dài: BẮT BUỘC từ 800 đến 1.100 chữ (tuyệt đối không viết tóm tắt ngắn).
        - Cấu trúc gồm 4 phần rõ ràng (dùng ký tự xuống dòng \\n\\n giữa các đoạn, mở đầu mỗi phần bằng tiêu đề phụ in hoa):
          1. BỨC TRANH ĐỜI THƯỜNG: Một quan sát hoặc tình huống thực tế gần gũi khiến người đọc thấy chính mình trong đó.
          2. NHÌN SÂU VÀO GỐC RỄ: Phân tích tâm lý hoặc triết lý sống (chánh niệm / Stoicism) đằng sau vấn đề một cách thấu cảm.
          3. ĐIỂM TỰA BÌNH YÊN: Góc nhìn chuyển hóa giúp người đọc thả lỏng và nhìn sự việc sáng suốt hơn.
          4. THỰC HÀNH NHỎ HÔM NAY: 1-2 gợi ý ứng dụng thực tế ngay trong ngày và lời chào ấm áp từ Cao Anh Hùng.
        - BẮT BUỘC trả về CHỈ một mảng JSON hợp lệ (tên thuộc tính và chuỗi dùng dấu ngoặc kép chuẩn JSON, không thêm lời dẫn) gồm {batch_n} phần tử theo cấu trúc:
          [{{"platform": "Substack", "title": "Tiêu đề giàu chất văn", "hook": "Subtitle 1-2 dòng gợi mở sâu sắc", "content": "Nội dung đầy đủ 800-1100 chữ", "tags": "", "image_keyword": "2-3 từ khóa tiếng Anh tìm ảnh thiên nhiên"}}]
        """
        sub_posts = _generate_json_with_retry(sub_prompt)

        for i in range(max(len(fb_posts), len(sub_posts))):
            if i < len(fb_posts) and isinstance(fb_posts[i], dict):
                fb_posts[i]["_day_idx"] = day_counter
                fb_posts[i]["pillar"] = pillar_name
                all_paired.append(fb_posts[i])
            if i < len(sub_posts) and isinstance(sub_posts[i], dict):
                sub_posts[i]["_day_idx"] = day_counter
                sub_posts[i]["pillar"] = pillar_name
                all_paired.append(sub_posts[i])
            day_counter += 1

        remaining -= batch_n

    return all_paired


# --- TÍNH PHÂN BỔ SỐ CẶP BÀI THEO TỶ LỆ % CỦA 4 TRỤC ---
def allocate_counts_by_ratio(total_pairs: int, ratios: dict) -> dict:
    total_weight = sum(ratios.values())
    if total_weight <= 0:
        raise ValueError("Tổng tỷ lệ % phải lớn hơn 0.")

    exact = {k: (v / total_weight) * total_pairs for k, v in ratios.items()}
    floored = {k: math.floor(val) for k, val in exact.items()}
    remainder = total_pairs - sum(floored.values())

    sorted_keys = sorted(exact.keys(), key=lambda k: exact[k] - floored[k], reverse=True)
    for k in sorted_keys[:remainder]:
        floored[k] += 1

    return floored


# --- GIAO DIỆN CHÍNH ---
st.title("🌿 Cao Anh Hùng Healing — Content Studio")
st.caption("Hệ thống sáng tạo nội dung & lên lịch tự động đa kênh (Facebook & Substack)")

if "suggested_topics" not in st.session_state:
    st.session_state["suggested_topics"] = []
if "generated_posts" not in st.session_state:
    st.session_state["generated_posts"] = []
if "next_schedule_date" not in st.session_state:
    st.session_state["next_schedule_date"] = date.today()
if "single_date" not in st.session_state:
    st.session_state["single_date"] = st.session_state["next_schedule_date"]
if "batch_date" not in st.session_state:
    st.session_state["batch_date"] = st.session_state["next_schedule_date"]

if st.button("📅 Đồng bộ ngày trống tiếp theo từ Google Sheets"):
    with st.spinner("Đang kiểm tra lịch trên Google Sheets..."):
        try:
            next_d = get_next_available_date()
            st.session_state["next_schedule_date"] = next_d
            for k in ["single_date", "batch_date"]:
                if k in st.session_state:
                    del st.session_state[k]
            st.session_state["last_sync_msg"] = f"✅ Đã đồng bộ ngày bắt đầu mới cho cả 2 chế độ: **{next_d.strftime('%d/%m/%Y')}**"
            st.rerun()
        except Exception as e:
            st.error(f"Không đọc được ngày từ Sheet: {e}")

if st.session_state.get("last_sync_msg"):
    st.success(st.session_state.pop("last_sync_msg"))

tab_single, tab_ratio = st.tabs([
    "🎯 Chế độ 1: Tạo theo từng Trục chủ đề",
    "📊 Chế độ 2: Phân bổ tự động theo Tỷ lệ 4 Trục",
])

# ==========================================
# TAB 1: TẠO THEO TỪNG TRỤC CHỦ ĐỀ
# ==========================================
with tab_single:
    pillar_keys = list(CONTENT_PILLARS.keys())
    p_col, b1_col = st.columns([2.5, 1.5])
    with p_col:
        selected_pillar = st.selectbox(
            "Chọn Trục nội dung:",
            options=pillar_keys,
            label_visibility="collapsed",
        )
    with b1_col:
        if st.button("💡 Gợi ý 5 chủ đề theo Trục này", use_container_width=True):
            with st.spinner(f"Đang tìm ý tưởng cho {selected_pillar}..."):
                st.session_state["suggested_topics"] = suggest_trending_topics(
                    selected_pillar, CONTENT_PILLARS[selected_pillar], 5
                )

    st.caption(f"📌 **Định hướng:** {CONTENT_PILLARS[selected_pillar]}")

    if st.session_state["suggested_topics"]:
        st.markdown("**Chọn nhanh một chủ đề gợi ý:**")
        for idx, t in enumerate(st.session_state["suggested_topics"]):
            if st.button(f"👉 {t}", key=f"topic_btn_{idx}"):
                st.session_state["selected_topic"] = t

    with st.form("create_content_form"):
        topic_input = st.text_input(
            "Chủ đề bài viết:",
            value=st.session_state.get("selected_topic", ""),
            placeholder="Ví dụ: Ảo Ảnh Kết Nối Giữa Dòng Chảy Số...",
        )
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            num_posts = st.number_input("Số cặp bài (FB + Substack):", min_value=1, max_value=7, value=1)
        with c2:
            start_date = st.date_input("Ngày bắt đầu đăng:", value=st.session_state["next_schedule_date"], key="single_date")
        with c3:
            fb_default_time = st.text_input("Giờ đăng Facebook:", value="08:00")
        with c4:
            sub_default_time = st.text_input("Giờ đăng Substack:", value="20:00")

        submitted_single = st.form_submit_button("✨ Tạo nội dung & Ảnh tự động", type="primary")

    if submitted_single:
        if not topic_input.strip():
            st.warning("Vui lòng nhập hoặc chọn một chủ đề!")
        else:
            progress_bar = st.progress(0, text="🚀 Bắt đầu khởi tạo nội dung...")
            progress_state = {"done": 0.0}
            total_units = float(num_posts) + 0.5

            def on_single_progress(msg: str, delta: float):
                pct = min(95, int((progress_state["done"] / total_units) * 100))
                progress_bar.progress(pct, text=f"{pct}% — {msg}")
                progress_state["done"] += delta

            try:
                posts = generate_posts(topic_input.strip(), selected_pillar, int(num_posts), on_single_progress)
                progress_bar.progress(95, text="95% — 🖼️ Đang tìm ảnh Unsplash phù hợp cho các bài...")
                attach_images_parallel(posts)

                for p in posts:
                    day_offset = p.get("_day_idx", 0)
                    p["schedule_date"] = (start_date + timedelta(days=day_offset)).strftime("%Y-%m-%d")
                    p["schedule_time"] = (
                        fb_default_time.strip()
                        if p.get("platform", "").lower() == "facebook"
                        else sub_default_time.strip()
                    )
                progress_bar.progress(100, text="100% — ✅ Hoàn tất!")
                st.session_state["generated_posts"] = posts
                st.success(f"Đã tạo xong {len(posts)} bài viết!")
            except Exception as e:
                st.error(f"Lỗi khi tạo nội dung: {e}")


# ==========================================
# TAB 2: PHÂN BỔ TỰ ĐỘNG THEO TỶ LỆ 4 TRỤC
# ==========================================
with tab_ratio:
    st.markdown("Thiết lập **tỷ lệ % nội dung** cho 4 trục (hệ thống tự động tính số cặp bài từng trục và rải đều qua các ngày):")

    r_cols = st.columns(4)
    default_ratios = [40, 30, 20, 10]
    ratio_inputs = {}
    for i, (p_name, p_desc) in enumerate(CONTENT_PILLARS.items()):
        with r_cols[i]:
            short_label = p_name.split(":")[0]
            ratio_inputs[p_name] = st.number_input(
                f"{short_label} (%)",
                min_value=0,
                max_value=100,
                value=default_ratios[i],
                step=5,
                help=f"{p_name}: {p_desc}",
            )

    total_pct = sum(ratio_inputs.values())
    if total_pct != 100:
        st.warning(f"⚠️ Tổng tỷ lệ hiện tại đang là **{total_pct}%** (khuyến nghị điều chỉnh cho tròn **100%**).")
    else:
        st.info("✅ Tổng tỷ lệ đã cân bằng chuẩn **100%**.")

    with st.form("ratio_batch_form"):
        rc1, rc2, rc3, rc4 = st.columns(4)
        with rc1:
            total_pairs_batch = st.number_input("Tổng số ngày / cặp bài:", min_value=2, max_value=30, value=7)
        with rc2:
            batch_start_date = st.date_input("Ngày bắt đầu chuỗi:", value=st.session_state["next_schedule_date"], key="batch_date")
        with rc3:
            batch_fb_time = st.text_input("Giờ đăng Facebook:", value="08:00", key="batch_fb_time")
        with rc4:
            batch_sub_time = st.text_input("Giờ đăng Substack:", value="20:00", key="batch_sub_time")

        try:
            preview_alloc = allocate_counts_by_ratio(int(total_pairs_batch), ratio_inputs)
            summary_str = " | ".join(
                [f"**{k.split(':')[0]}**: {v} cặp" for k, v in preview_alloc.items()]
            )
            st.markdown(f"📋 **Phân bổ dự kiến:** {summary_str}")
        except Exception:
            pass

        submitted_batch = st.form_submit_button("🚀 Tự động gợi ý & Viết trọn bộ theo Tỷ lệ 4 Trục", type="primary")

    if submitted_batch:
        if total_pct <= 0:
            st.error("Vui lòng đặt tỷ lệ % lớn hơn 0.")
        else:
            try:
                alloc = allocate_counts_by_ratio(int(total_pairs_batch), ratio_inputs)
                day_buckets = []
                active_pillars = [(k, v) for k, v in alloc.items() if v > 0]

                total_units = float(total_pairs_batch) + len(active_pillars) * 0.25 + 1.0
                progress_state_batch = {"done": 0.0}
                progress_bar = st.progress(0, text="0% — 🚀 Đang khởi tạo kế hoạch đa trục...")

                def on_batch_progress(msg: str, delta: float):
                    pct = min(90, int((progress_state_batch["done"] / total_units) * 100))
                    progress_bar.progress(pct, text=f"{pct}% — {msg}")
                    progress_state_batch["done"] += delta

                for p_name, count in active_pillars:
                    on_batch_progress(f"💡 Đang lên ý tưởng chủ đề cho {p_name}...", 0.25)
                    topics = suggest_trending_topics(p_name, CONTENT_PILLARS[p_name], count)
                    topic_seed = " ; ".join(topics[:count]) if topics else p_name

                    generated = generate_posts(topic_seed, p_name, count, on_batch_progress)

                    for idx_pair in range(0, len(generated), 2):
                        pair_slice = generated[idx_pair : idx_pair + 2]
                        day_buckets.append(pair_slice)

                progress_bar.progress(92, text="92% — 🖼️ Đang tải đồng loạt ảnh Unsplash cho toàn bộ bài viết...")
                all_items_flat = [item for pair in day_buckets for item in pair]
                attach_images_parallel(all_items_flat)

                random.shuffle(day_buckets)

                final_batch_posts = []
                for day_offset, pair_items in enumerate(day_buckets):
                    sched_d = (batch_start_date + timedelta(days=day_offset)).strftime("%Y-%m-%d")
                    for item in pair_items:
                        item["schedule_date"] = sched_d
                        item["schedule_time"] = (
                            batch_fb_time.strip()
                            if item.get("platform", "").lower() == "facebook"
                            else batch_sub_time.strip()
                        )
                        final_batch_posts.append(item)

                progress_bar.progress(100, text="100% — ✅ Hoàn tất trọn bộ!")
                st.session_state["generated_posts"] = final_batch_posts
                st.success(f"✅ Đã tạo trọn bộ {len(final_batch_posts)} bài viết phân bổ đúng tỷ lệ 4 trục!")
            except Exception as e:
                st.error(f"Lỗi khi tạo loạt bài theo tỷ lệ: {e}")


# ==========================================
# KHU VỰC XEM TRƯỚC & LƯU GOOGLE SHEETS
# ==========================================
if st.session_state["generated_posts"]:
    st.divider()
    st.subheader("📝 Xem trước & Chỉnh sửa trước khi lên lịch")

    posts_to_keep = []
    for idx, post in enumerate(st.session_state["generated_posts"]):
        st.markdown("---")
        h_col1, h_col2 = st.columns([4, 1])
        with h_col1:
            pillar_tag = f" — *{post['pillar'].split(':')[0]}*" if post.get("pillar") else ""
            st.markdown(f"### [{post['platform']}] Bài #{idx + 1}{pillar_tag}")
        with h_col2:
            remove = st.checkbox("🗑️ Hủy bài này", key=f"del_{idx}")

        if remove:
            continue

        p_col1, p_col2 = st.columns([2, 1])
        with p_col1:
            post["title"] = st.text_input("Tiêu đề:", value=post.get("title", ""), key=f"title_{idx}")
            post["hook"] = st.text_input("Hook / Subtitle:", value=post.get("hook", ""), key=f"hook_{idx}")
            word_count = len(post.get("content", "").split())
            post["content"] = st.text_area(
                f"Nội dung ({word_count} từ):",
                value=post.get("content", ""),
                height=260 if post["platform"] == "Substack" else 160,
                key=f"content_{idx}",
            )
            post["tags"] = st.text_input("Hashtags:", value=post.get("tags", ""), key=f"tags_{idx}")

        with p_col2:
            d_col, t_col = st.columns(2)
            with d_col:
                post["schedule_date"] = st.text_input(
                    "Ngày (YYYY-MM-DD):", value=post.get("schedule_date", ""), key=f"date_{idx}"
                )
            with t_col:
                post["schedule_time"] = st.text_input(
                    "Giờ (HH:MM):", value=post.get("schedule_time", ""), key=f"time_{idx}"
                )
            post["image_url"] = st.text_input(
                "Link ảnh:", value=post.get("image_url", ""), key=f"img_{idx}"
            )
            if post["image_url"]:
                st.image(post["image_url"])

        posts_to_keep.append(post)

    if posts_to_keep:
        if st.button("🚀 Lưu TẤT CẢ vào Google Sheets", type="primary"):
            with st.spinner("Đang đẩy lịch đăng lên Google Sheets..."):
                try:
                    sheet = get_gsheet()
                    rows_to_append = []
                    for p in posts_to_keep:
                        rows_to_append.append([
                            "Approved",
                            p["schedule_date"],
                            p["schedule_time"],
                            p["platform"],
                            p["title"],
                            p["hook"],
                            p["content"],
                            p["tags"],
                            p["image_url"],
                        ])
                    sheet.append_rows(rows_to_append)

                    next_d = get_next_available_date()
                    st.session_state["next_schedule_date"] = next_d
                    for k in ["single_date", "batch_date"]:
                        if k in st.session_state:
                            del st.session_state[k]

                    st.session_state["generated_posts"] = []
                    st.session_state["last_save_msg"] = (
                        f"✅ Đã lưu thành công {len(rows_to_append)} bài lên Google Sheets! "
                        f"Ngày trống tiếp theo: {next_d.strftime('%d/%m/%Y')}"
                    )
                    st.rerun()
                except Exception as e:
                    st.error(f"Lỗi khi lưu Google Sheets: {e}")

if st.session_state.get("last_save_msg"):
    st.success(st.session_state.pop("last_save_msg"))
