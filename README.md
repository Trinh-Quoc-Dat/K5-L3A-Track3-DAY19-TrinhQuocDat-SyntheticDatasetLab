# LAB 19 · Dataset từ environment của bạn

**Dựng một environment nhỏ có verifier, rồi dùng nó để sinh và lọc một dataset của riêng bạn.**

Đề tài, công cụ, model, ngôn ngữ, cách làm: bạn chọn. Không có starter pack, không có bước bắt buộc.
Nhóm 1–3 người · 105 phút trong buổi · nộp 12:45–13:00.

![Task, environment, model, verifier, dataset; thử lừa verifier trước](assets/lab19-loop.svg)

## Hai phần

1. **Environment.** Một chỗ để model làm việc, và code biết thế nào là đúng.
   Tự hỏi: code chấm được không? Model có lúc đúng lúc sai không? Lừa được verifier không?
2. **Dataset.** Cho model chạy trong đó nhiều lần, giữ những gì verifier chấp nhận.

![Nhiều lượt chạy qua verifier; giữ một phần, phần bị loại có lý do](assets/lab19-funnel.svg)

### Vì sao chọn độ khó ở giữa

Task mà model luôn đúng hoặc luôn sai cho cùng một kết quả ở mọi lượt, nên verifier không phân biệt được gì.
Hình dưới tính tỉ lệ task có cả PASS lẫn FAIL theo pass rate *p* và số lượt *k*: `1 − pᵏ − (1 − p)ᵏ`.

![Tỉ lệ task có cả PASS lẫn FAIL theo pass rate và số lượt](assets/lab19-passrate.svg)

## Nộp ba thứ, kể cả những gì không chạy

![Ba thứ cần nộp: code, dataset, README](assets/lab19-deliverables.svg)

Miễn phí, máy chấm được, đo trung thực. Không cộng điểm cho dataset lớn. Cách chấm: [RUBRIC.md](RUBRIC.md).

## Guide tương tác

Mở [`guide/index.html`](guide/index.html) trong trình duyệt (chạy offline): định hướng hai phần, vài trang
"hiểu thêm" có tương tác, công cụ, cách nộp, **24 tài liệu đọc thêm** và hỏi đáp.

[![Guide tương tác LAB 19](assets/guide-preview.png)](guide/index.html)

---

## Bài làm · lập lịch công việc có ràng buộc

**Mục tiêu.** Với mỗi seed, environment sinh 6 công việc, 3 nhân viên và 8 khung giờ. Mỗi công việc có thời lượng, kỹ năng cần thiết, thời điểm sớm nhất, hạn chót và có thể phụ thuộc một việc trước đó. Model phải xuất JSON phân công đủ 6 việc. Đây là bài toán nhỏ nhưng kiểm tra được nhiều lỗi thường gặp của agent lập kế hoạch.

**Environment và verifier.** `lab19.py` tạo task xác định theo seed, dùng lời giải tham chiếu bằng quay lui để xác nhận task giải được. Verifier chỉ nhận đúng một JSON object với `assignments`, mỗi phần tử gồm `job`, `worker`, `start`. Nó kiểm tra đủ và không trùng việc, kiểu dữ liệu và mã nhân viên, kỹ năng, cửa sổ thời gian, xung đột lịch nhân viên và quan hệ trước–sau. Mỗi FAIL có mã lý do. Không gửi lời giải tham chiếu cho model.

**Model và cách sinh.** Mặc định `openai/gpt-oss-20b` qua Groq Chat Completions, temperature 0.8, 12 task × 4 lượt/task; phiên hiện tại dùng `reasoning_effort=low`, `max_completion_tokens=2048` và JSON object mode. Model `llama-3.1-8b-instant` được chọn ban đầu trả HTTP 404 `model_not_found` trên khóa hiện tại, nên đã thay. Từng output thô, seed, cấu hình model, phiên bản request, finish reason và token usage được ghi nối tiếp vào `data/pool.jsonl`; lệnh có thể chạy lại để tiếp tục các ID chưa ghi. `audit` chấm lại toàn bộ pool, giữ các lịch PASS khác nhau theo task trong `data/accepted.jsonl`, ghi toàn bộ các lượt còn lại cùng lý do trong `data/rejected.jsonl` và tính `data/stats.json`. Dedupe dựa trên phân công đã chuẩn hóa, không dựa trên chuỗi JSON.

Mở `.env` trong thư mục gốc, thay `GROQ_API_KEY=` bằng `GROQ_API_KEY=khóa_của_bạn`. Không ghi khóa vào README hay commit file `.env`.

```powershell
python lab19.py redteam
python -m unittest discover -s tests -v
python lab19.py models
python lab19.py generate --tasks 12 --samples 4 --seed 0
python lab19.py audit
```

Nếu dùng CMD, các lệnh `python` tương tự. Muốn đổi model dùng `--model MODEL_ID`; đổi số lượt dùng `--tasks`, `--samples`, `--seed`. Cần dùng cùng model và cấu hình khi tiếp tục một pool. Khóa đọc từ biến môi trường hoặc `.env` (biến môi trường được ưu tiên), không lưu trong dataset.

**Tự thử lừa verifier.** `python lab19.py redteam` lưu `data/redteam.jsonl`: lịch tham chiếu hợp lệ, output rỗng, văn bản bọc JSON, thiếu việc, lặp việc, `start` kiểu boolean và trường JSON thừa. Mỗi ca có kỳ vọng và kết quả thật. Bản verifier sơ sài chỉ xem output có chứa `assignments` sẽ bị lừa bởi các ca thiếu/lặp việc; verifier hiện tại kiểm tra toàn bộ lịch. Đây là thử nghiệm theo ca được dựng thủ công, chưa phải bằng chứng rằng verifier không còn lỗ hổng.

**Kết quả thực đo.** 100 seed đầu có lời giải tham chiếu hợp lệ; 5 kiểm thử unit qua; 7/7 ca red team khớp kỳ vọng. Pool có **49 lượt Groq thật**: 48 lượt ở cấu hình mới (12 task × 4) và 1 lượt pilot cũ. Trong 48 lượt mới, **41/48 PASS (85,42%)**; 6/12 task có cả PASS và FAIL. Lượt pilot dùng giới hạn 700 completion token, trong đó 698 reasoning token, trả nội dung rỗng và FAIL `invalid_json`; tính cả pilot, **41/49 PASS (83,67%)**, 7/12 task có cả PASS và FAIL. Trong 41 lượt PASS, 3 lịch trùng lời giải đã giữ trên cùng task; sau dedupe còn **38 mẫu giữ**. File `data/rejected.jsonl` có **11 lượt**: `duplicate_solution` 3, `invalid_json` 1, `missing_job` 2, `precedence` 3, `time_window` 2. Các số trên được tính lại bằng `python lab19.py audit` từ `data/pool.jsonl`; mỗi bản ghi giữ output thô và token usage. Lượt pilot FAIL vẫn được giữ, không đổi nhãn.

**Giới hạn.** Lịch được sinh từ quy tắc giả lập, không phản ánh giờ làm, ngày nghỉ hoặc sở thích của người thật. Verifier kiểm tra kết quả cuối và format, không chấm chất lượng diễn giải hay đường suy luận. Dữ liệu phụ thuộc model, cấu hình và quota Groq tại thời điểm chạy; số liệu chạy lại có thể khác dù cùng seed. AI coding assistant đã hỗ trợ triển khai, nhưng các kết quả trên được lấy từ lệnh chạy thực tế.
