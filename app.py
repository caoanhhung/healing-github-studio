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
    return json.loads(cleaned)


def generate_posts(topic: str, num_posts: int):
    api_key = get_secret("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)
    all_posts = []

    # 1. Lệnh gọi riêng cho Facebook (180 - 250 chữ)
    fb_prompt = f"""
    {BRAND_PROMPT}
    Chủ đề gốc: {topic}
    Hãy viết CHÍNH XÁC {num_posts} bài đăng Facebook (mỗi bài khai thác một góc nhìn khác nhau).
    Yêu cầu:
    - Độ dài mỗi bài: 180 - 250 chữ, chia 3-4 đoạn ngắn dễ đọc trên điện thoại.
    - Kết thúc bằng 1 câu hỏi nhẹ nhàng gợi mở tương tác.
    - Trả về CHỈ mảng JSON hợp lệ gồm {num_posts} phần tử theo cấu trúc:
      [{{"platform": "Facebook", "title": "Tiêu đề ngắn gọn", "hook": "Câu mở đầu chạm cảm xúc", "content": "Nội dung bài Facebook", "tags": "#CaoAnhHungHealing #ChuaLanh #ChanhNiem", "image_keyword": "2-3 từ khóa tiếng Anh tìm ảnh thiên nhiên"}}]
    """
    fb_res = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=fb_prompt,
    )
    all_posts.extend(_parse_json_safe(fb_res.text))

    # 2. Lệnh gọi riêng cho Substack (bắt buộc 800 - 1.100 chữ)
    sub_prompt = f"""
    {BRAND_PROMPT}
    Chủ đề gốc: {topic}
    Hãy viết CHÍNH XÁC {num_posts} bài bản tin chuyên sâu cho Substack (mỗi bài khai thác một khía cạnh khác nhau).
    Yêu cầu BẮT BUỘC về độ dài và cấu trúc cho MỖI bài:
    - Độ dài: BẮT BUỘC từ 800 đến 1.100 chữ (tuyệt đối không viết tóm tắt ngắn).
    - Cấu trúc gồm 4 phần rõ ràng (dùng ký tự xuống dòng \\n\\n giữa các đoạn, mở đầu mỗi phần bằng tiêu đề phụ in hoa):
      1. BỨC TRANH ĐỜI THƯỜNG: Một quan sát hoặc tình huống thực tế gần gũi khiến người đọc thấy chính mình trong đó.
      2. NHÌN SÂU VÀO GỐC RỄ: Phân tích tâm lý hoặc triết lý sống (chánh niệm / Stoicism) đằng sau vấn đề một cách thấu cảm.
      3. ĐIỂM TỰA BÌNH YÊN: Góc nhìn chuyển hóa giúp người đọc thả lỏng và nhìn sự việc sáng suốt hơn.
      4. THỰC HÀNH NHỎ HÔM NAY: 1-2 gợi ý ứng dụng thực tế ngay trong ngày và lời chào ấm áp từ Cao Anh Hùng.
    - Trả về CHỈ mảng JSON hợp lệ gồm {num_posts} phần tử theo cấu trúc:
      [{{"platform": "Substack", "title": "Tiêu đề giàu chất văn", "hook": "Subtitle 1-2 dòng gợi mở sâu sắc", "content": "Nội dung đầy đủ 800-1100 chữ", "tags": "", "image_keyword": "2-3 từ khóa tiếng Anh tìm ảnh thiên nhiên"}}]
    """
    sub_res = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=sub_prompt,
    )
    all_posts.extend(_parse_json_safe(sub_res.text))

    return all_posts