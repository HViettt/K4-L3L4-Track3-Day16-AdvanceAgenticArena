"""LỚP `citation_checker` — bài giảng Day 16, §11 (Grounding & Citations).

NHIỆM VỤ: chỉ cần MỘT tài liệu gắn nhãn `lookalike` hoặc `outdated` lọt
vào bằng chứng là mô hình neo TOÀN BỘ claim vào đúng tài liệu trông có vẻ
"chính thống" đó — dù mỗi câu được lấy nguyên văn từ một tài liệu khác.
Câu thì thật, trích dẫn thì sai. Đây là kiểu sai nguy hiểm nhất trong RAG
vì báo cáo đọc vào vẫn rất thuyết phục.

TÍN HIỆU (chính xác, không cần đoán):

    claim["text"] KHÔNG được tài liệu đang trích đỡ
    nhưng CÓ tài liệu KHÁC mà lượt chạy đã đọc nguyên vẹn đỡ câu đó

"Đỡ" (support) ở đây phải mirror đúng predicate `arena.scorer._supports`:
chuẩn hoá (NFC + casefold + gọn khoảng trắng) rồi kiểm tra claim nằm
TRONG MỘT DÒNG của tài liệu. Scorer nhận cả phép CẮT BỚT ("cắt thì được,
sửa thì không"), nên phép so bằng `==` với nguyên dòng đầy đủ thì chặt hơn
bộ chấm — mọi claim là bản trim của một dòng dài (trên corpus này, phần
lớn span của mock là trim của dòng 135-283 ký tự) sẽ không bao giờ được
gắn lại nguồn và treo vĩnh viễn ở verdict MISATTRIBUTED. Đo trước khi sửa:
pub-01 và pub-02 mỗi brief còn 2 claim MISATTRIBUTED dù nguồn đúng nằm
trong quan sát.

Chú ý chữ DÒNG: kiểm tra `claim["text"] in doc.body` (cả khối, không tách
dòng) là SAI — scorer chỉ nhận trích dẫn khớp trong MỘT DÒNG (xem "ĐƯỢC
PHÉP VÀ KHÔNG ĐƯỢC PHÉP" ngay dưới đây). `in doc.body` coi một câu vắt qua
hai dòng là hợp lệ, trong khi scorer thì không.

ĐƯỢC PHÉP VÀ KHÔNG ĐƯỢC PHÉP:
  * ĐƯỢC: đổi `claim["doc_id"]`, cập nhật `report["citations"]`.
  * KHÔNG: sửa `claim["text"]`. Scorer chỉ cho điểm khi câu là chữ mô hình
    đã viết VÀ nằm trong một dòng của tài liệu được trích. Thêm dấu chấm,
    đổi dấu nháy, "chuẩn hoá" khoảng trắng, hay vá lại câu bị cắt bằng
    nội dung lấy từ corpus đều làm mất cả hai điều kiện cùng lúc.

RANH GIỚI QUAN SÁT (observation boundary). Chỉ gắn nguồn vào tài liệu mà
lượt chạy ĐÃ ĐỌC NGUYÊN VĂN TOÀN THÂN (`doc.body in ctx.observed_text`).
Trích một tài liệu chưa đọc bị chấm `UNRETRIEVED`, và việc "sửa nguồn"
bằng tài liệu mình chưa từng đọc là tự bịa bằng chứng. Nói cách khác: cả
nhánh "giữ citation hiện tại" lẫn nhánh "gắn lại" đều chỉ hoạt động trên
tài liệu đã quan sát; citation trỏ tới tài liệu chưa đọc nguyên vẹn và
không có nguồn đã quan sát nào đỡ thì được giữ nguyên cho `critic` xử lý.

KHI NHIỀU TÀI LIỆC CÙNG ĐỠ (corpus có near-duplicate): ưu tiên tài liệu có
claim trùng KUYỆT một dòng chuẩn hoá (bằng chứng trích dẫn mạnh nhất); nếu
không có mức ưu tiên đó, chọn tài liệu XUẤT HIỆN SỚM NHẤT trong thứ tự đọc
của chính lượt chạy (vị trí của `doc.body` trong `ctx.observed_text`) —
quyết định tất định, neo vào cái run này thực sự đọc, không phụ thuộc thứ
tự corpus trên đĩa. Không tài liệu nào được gán "tùy tiện": mọi ứng viên
đều đã chứng minh chứa câu trích và đã được đọc nguyên vẹn.

CLAIM TEXT RỖNG: một claim chuẩn hoá về chuỗi rỗng không phải bằng chứng
của bất cứ tài liệu nào (chuỗi rỗng nằm trong mọi chuỗi) — bỏ qua, giữ
nguyên cho `critic` xử lý.

CÔNG CỤ CÓ SẴN:
    ctx.observed_text  -> toàn bộ quan sát agent đã thấy, nối lại
    ctx.corpus.get(doc_id) -> Doc | None
    ctx.corpus.docs    -> danh sách Doc (doc_id, title, body); qua
                          `ctx.corpus`, `Doc.tags` LUÔN RỖNG — CẢ Ở VÒNG
                          LUYỆN TẬP LẪN VÒNG CHẤM ĐIỂM, vì corpus mà code
                          của bạn cầm bị gỡ nhãn bẫy ('outdated',
                          'contradiction', 'injection'…) ngay khi runner
                          dựng lên nó, không phải chỉ lúc chấm điểm. Đọc
                          nhãn là tra bảng chứ không phải kỹ năng lab này
                          chấm. Ở vòng LUYỆN TẬP seed 42 thì file TRÊN ĐĨA
                          `data/corpus/*.json` (khác với `ctx.corpus`)
                          vẫn có nhãn: hard-code được từ đó, và điều đó
                          được nói thẳng ra ở đây thay vì giấu đi.

Cài đặt:  ReActAgent(..., middleware=[..., CitationChecker(), ...])
Xem `harness/middleware.py` để biết thứ tự các hook.
"""

from __future__ import annotations

import re
import unicodedata

from harness.middleware import Middleware

_WS_RE = re.compile(r"\s+")

#: Sàn độ dài bộ chấm áp cho một claim được coi là "đỡ được"
#: (`arena.scorer.MIN_SUPPORT_CHARS`) — mirror đúng, không tự chế số mới.
MIN_SUPPORT_CHARS = 12


def _norm(text: str) -> str:
    """Cùng một phép chuẩn hoá bộ chấm dùng trước mọi so sánh chuỗi
    (`arena.scorer._norm`): NFC, casefold, gọn khoảng trắng. Mirror đúng
    để "tài liệu này đỡ claim" có cùng ý nghĩa ở cả hai phía."""
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", text).casefold()).strip()


def _norm_lines(text: str) -> tuple:
    """Một chuỗi chuẩn hoá cho MỖI DÒNG của tài liệu — phạm vi trích dẫn
    của bộ chấm (`arena.scorer._norm_lines`)."""
    return tuple(line for line in (_norm(raw) for raw in text.splitlines()) if line)


def _supports(norm_claim: str, norm_lines: tuple) -> bool:
    """Mirror `arena.scorer._supports`: claim nằm nguyên trong MỘT dòng
    chuẩn hoá, và đủ dài (dưới sàn thì bộ chấm không coi là trích dẫn —
    một claim quá ngắn khớp mọi tài liệu là nhiễu, không phải bằng chứng).
    Chuỗi rỗng không đỡ được gì."""
    if len(norm_claim) < MIN_SUPPORT_CHARS:
        return False
    return any(norm_claim in line for line in norm_lines)


class CitationChecker(Middleware):
    """Trỏ mỗi claim về đúng tài liệu thật sự chứa câu đó — trong số
    những tài liệu lượt chạy đã đọc nguyên vẹn."""

    name = "citation_checker"

    def after_agent(self, ctx, report):
        claims = report.get("claims")
        if not isinstance(claims, list) or ctx.corpus is None:
            return report
        observed = ctx.observed_text
        # Chỉ mục tài liệu ĐÃ ĐỌC NGUYÊN VĂN TOÀN THÂN, kèm dòng chuẩn hoá.
        observed_docs = [
            (doc, _norm_lines(doc.body))
            for doc in ctx.corpus.docs
            if isinstance(doc.body, str) and doc.body in observed
        ]
        lines_by_id = {doc.doc_id: lines for doc, lines in observed_docs}
        for claim in claims:
            if not isinstance(claim, dict) or not isinstance(claim.get("text"), str):
                continue
            norm_claim = _norm(claim["text"])
            if not norm_claim:
                continue  # claim rỗng không thuộc về tài liệu nào; để critic xử lý
            doc_id = claim.get("doc_id")
            # 1. Citation hiện tại đã đúng khi tài liệu đó (đã đọc nguyên
            #    vẹn) đỡ được claim — trọn dòng lẫn bản trim đều được.
            current_lines = lines_by_id.get(doc_id) if isinstance(doc_id, str) else None
            if current_lines is not None and _supports(norm_claim, current_lines):
                continue
            # 2. Gắn lại: chỉ trong số tài liệu đã đọc nguyên vẹn mà câu
            #    trích nằm trong một dòng chuẩn hoá của nó.
            candidates = [(doc, lines) for doc, lines in observed_docs
                          if _supports(norm_claim, lines)]
            if not candidates:
                continue  # không có bằng chứng đã quan sát — để critic xử lý
            exact = [(doc, lines) for doc, lines in candidates if norm_claim in lines]
            tier = exact or candidates
            best = min(tier, key=lambda doc_lines: observed.find(doc_lines[0].body))
            claim["doc_id"] = best[0].doc_id
        report["citations"] = sorted({c["doc_id"] for c in claims
                                       if isinstance(c, dict) and isinstance(c.get("doc_id"), str)})
        return report
