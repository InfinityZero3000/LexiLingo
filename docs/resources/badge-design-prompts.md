# Badge Design Prompts — LexiLingo

**Hướng thiết kế: badge minh họa học tập có hình dáng tự do, nét vẽ gọn và hoàn thiện.** Giữ đủ **44 asset cũ + 33 asset mới = 77 prompt**. Mỗi prompt đầy đủ, copy riêng để tạo một ảnh.

## Ý đồ thiết kế

Mỗi thành tích có hình dáng riêng do chính chủ thể tạo ra: trang sách và bookmark, ngọn lửa và tờ lịch, cú đêm đậu trên sách, tai nghe ôm thẻ transcript. Có thể lệch tâm nhẹ, chồng lớp hoặc có đường cong mềm. Toàn bộ bộ ảnh thống nhất ở nét viền, bảng màu, mức chi tiết và cảm giác minh họa, không thống nhất bằng một khung hình cố định.

Bộ rank chỉ tham chiếu **độ rõ của hình khối, sự nhất quán của nét vẽ và cách tiết chế chi tiết**. Không sao chép hình thoi, khung khiên, cánh, crown hay bố cục của rank. Badge nên hợp một app học ngôn ngữ hiện đại: thân thiện, có chủ ý và đáng sưu tập, không mang mỹ thuật vật phẩm RPG/esports.

### Tiêu chí hình ảnh

| Thành phần | Định hướng |
|---|---|
| Silhouette | Tự do theo từng chủ thể; không ép mọi ảnh vào khiên, tròn hoặc hình thoi |
| Nét | Viền mực tối vừa phải, đều và bo góc tự nhiên; rõ ở kích thước nhỏ |
| Màu | 3–5 màu phối có chủ đích: blue của app, cream, amber, green, violet hoặc coral theo chủ thể |
| Độ nổi | Màu matte phẳng; tối đa một mảng tối đơn giản để phân biệt vật chồng lên nhau |
| Bố cục | Một chủ thể hoặc một nhóm gắn kết, tối đa hai chi tiết phụ; chừa khoảng thở |
| Chất minh họa | Ấm, bình tĩnh, có đặc điểm riêng; không ảnh 3D nhựa bóng, không fantasy hay icon stock game |
| Thay đổi theo cấp | Tăng ý nghĩa và mức hoàn thiện của nhóm đồ vật, như thêm bookmark, sách hoặc dụng cụ học; không thêm giáp, gem, crown theo rarity |
| Nền | Alpha thật, kể cả khoảng rỗng giữa các chi tiết; không bóng đổ ngoài chủ thể |
| Chữ và số | Không vẽ trong ảnh; tên và mốc do UI hiển thị ngoài badge |

“Trông AI” không phải một thuộc tính có thể loại bỏ chỉ bằng câu lệnh. Các prompt xử lý những dấu hiệu cụ thể: hạn chế chuyển sắc bóng, phản chiếu giả, chi tiết thừa, đối xứng trang trí vô nghĩa, hạt sáng và biểu tượng quá rườm rà. Chất lượng cần được duyệt bằng mắt sau khi tạo.

## Cách sử dụng

1. Chọn asset ở phần A hoặc B và copy nguyên khối prompt. Không cần ghép prefix, không bắt buộc đính kèm rank.
2. Nếu cần reference, dùng một ảnh rank chỉ để minh họa cách vẽ rõ gọn, hoặc một badge đã duyệt trong hướng tự do này. Ghi rõ reference về nét/màu, không phải ảnh nền cần giữ nguyên.
3. Khi sửa ảnh badge cũ, có thể đính kèm nó để giữ chủ đề và cá tính bố cục, nhưng yêu cầu dựng lại bằng chất minh họa tiết chế. Không giữ các hiệu ứng ánh sáng hoặc chi tiết fantasy chỉ vì có trong ảnh cũ.
4. Generate thử ba chủ thể khác nhau, ví dụ sách, streak và cú đêm, rồi đặt cạnh nhau ở 48/64/96 px. Duyệt sự đồng nhất của nét và màu trước khi làm cả bộ; các silhouette phải có sự khác biệt.
5. Xuất PNG RGBA nền trong suốt, bản gốc 1024 × 1024 nếu hỗ trợ, bản dùng trong app 512 × 512. Giữ canvas vuông, padding cân bằng và tỉ trọng thị giác tương đương; không crop sát từng hình.
6. Phần A giữ đúng tên file trong `flutter-app/assets/badges/`. Phần B dùng tên mới đã đề xuất và cần được nối mapper/logic trước khi hiển thị trong app.

`common-lesson-silver-preview.png` ở thư mục preview là thử nghiệm cũ theo hướng khóa khung rank, **không phải mẫu chuẩn cho bộ prompt này**. Chưa tạo hoặc duyệt ảnh mẫu theo hướng tự do mới. `badge-viewer.html` là công cụ xem ảnh; bộ rank gốc vẫn được giữ nguyên.

## A. Toàn bộ 44 asset cũ — thiết kế lại, giữ tên file

## A — Lesson

### `common-lesson.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: common-lesson.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream-colored book with a blue cover and a short amber bookmark peeking out. Let the two spread pages define a gently scalloped top edge, with the cover forming the lower silhouette. Three large page shapes only, no page writing. Calm, welcoming first-lesson character.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `rare-lesson.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: rare-lesson.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book, slightly angled, with a blue cover and one long amber bookmark curving over the lower-right corner. The bookmark creates an offset silhouette around the book. Keep the pages broad and the composition airy; no surrounding frame.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `epic-lesson.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: epic-lesson.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open blue-covered book resting against a second closed violet book, with one small green sprig emerging from the gap. The overlapping books form a low, irregular stepped silhouette. Clear broad pages, one folded page corner, no tiny linework.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `legendary-lesson.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: legendary-lesson.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book over two compact blue and muted gold book spines, with a small graduation cap tilted on the upper-right corner. The cap and books define the entire silhouette. Convey accumulated learning through the objects, with generous negative space and no surrounding medal.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## A — Vocabulary

### `common-vocabulary.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: common-vocabulary.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two overlapping cream vocabulary cards, one slightly rotated, held by a blue corner clip. Put one simple amber leaf pictogram on the front card, no letters. The card corners and clip form a compact irregular silhouette.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `rare-vocabulary.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: rare-vocabulary.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Three broad cream vocabulary cards fanning gently from a blue card holder. A single amber leaf pictogram sits on the front card. The card fan creates a naturally stepped outline; no decorative backing shape.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `epic-vocabulary.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: epic-vocabulary.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A compact violet vocabulary-card box with two cream flashcards rising at different angles and one amber page tab. Use the opening and overlapping cards to suggest an organized growing collection. Keep the outline open and asymmetrical.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `legendary-vocabulary.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: legendary-vocabulary.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A substantial blue dictionary with a cream page block, three broad amber index tabs and one vocabulary card tucked diagonally under its cover. The tabs and card form the silhouette. No letters, ornamental spine, gem or crest.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## A — Streak

### `streak3.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: streak3.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
One small orange flame with a broad amber inner shape, rising from a tiny rounded blue base. The flame itself forms the silhouette, with a gentle lean to the right. No face or sparks.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `streak7.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: streak7.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A warm orange flame rising in front of a compact cream calendar leaf with a blue binding. Show one large amber checkmark on the calendar rather than digits or a grid. Keep the flame and folded paper visually connected.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `streak14.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: streak14.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two offset cream calendar leaves with one orange flame overlapping their lower edges, blue binding at the top. The staggered paper corners create the outline. One bold checkmark only; no tiny calendar cells.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `streak30.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: streak30.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An orange flame cradled by a gently curved blue calendar page. A broad cream page corner curls outward on the right, giving the badge a distinctive flowing outline. One amber checkmark, no digits or fine grid.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `streak90.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: streak90.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A confident upright orange flame in front of three fanned cream calendar pages, with a short violet binding and a warm amber folded corner. The fan and flame make a tall rounded silhouette; retain broad spaces between elements.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `streak365.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: streak365.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A warm orange flame nested between the two open pages of a thick cream year planner, blue cover below and one amber bookmark curling downward. The planner and flame create an organic upward silhouette. No wreath, crown or explosive effects.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## A — Quiz, course và voice

### `first-perfect.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: first-perfect.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
One bold amber checkmark resting across a small cream quiz sheet with a blue folded corner. The checkmark reaches just beyond the paper edge and defines part of the outline. No score, seal or enclosing shape.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `100%.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: 100%.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A cream quiz sheet with a broad green checkmark and a blue pencil resting diagonally across its lower edge. Use the paper corner and pencil tip to create a compact asymmetrical silhouette. Do not render the filename, digits or percent sign.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `perfect-10.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: perfect-10.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two overlapping cream quiz sheets held by a violet top clip, with one broad green checkmark on the front sheet. An amber folded corner adds warmth. Let the sheet edges and clip form the outline; no medal backing.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `perfect-50.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: perfect-50.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A small blue clipboard holding two cream quiz sheets, one bold green checkmark centered on the front, and an amber pencil tucked behind the right edge. Clean overlapping shapes convey a well-practiced learner. No score or ornamental frame.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `quiz-champion.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: quiz-champion.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A modest warm amber trophy cup with a blue foot and two broad rounded handles. One cream quiz card with a green checkmark leans against its base. The handles and leaning card make the outer silhouette. A friendly classroom award, not an esports trophy.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `course-graduate.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: course-graduate.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A dark blue graduation cap tilted gently over a rolled cream diploma with a short amber tie. Let the cap corner, diploma ends and tie define the shape. Use simple matte surfaces, a broad short tassel and no written text.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `course-master.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: course-master.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A blue graduation cap resting on two compact cream-and-violet books, with one rolled diploma tucked beside them and an amber band around it. Build a balanced but slightly offset silhouette from these objects. No circular seal or crown.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `voice-starter.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: voice-starter.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
One rounded blue microphone with a cream capsule and a short amber support, tilted slightly to the right. Its capsule and U-shaped support form the outline. Use two broad grille bars only, no tiny mesh.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `voice-pro.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: voice-pro.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A blue and violet microphone with a cream capsule, paired with one rounded amber speech bubble tucked behind its upper-left edge. The speech bubble and microphone create a lively open silhouette. No stage lighting or performer imagery.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `pronunciation-pro.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: pronunciation-pro.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A cream speech bubble carrying three broad blue waveform bars, with a small amber microphone capsule at the lower edge. The bubble tail and capsule form the silhouette. Keep the waveform readable and restrained, no glow or neon.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## A — Level

### `lv25.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: lv25.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A cream notebook standing slightly open, blue cover and one small green sprout emerging beside its bottom corner. The book and sprout form the outline; a simple beginning of growth.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `lv50.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: lv50.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A cream notebook with blue cover beside a small green sprout with two broad leaves, standing on a single amber step. Let the leaf tips and step shape define the outline.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `lv100.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: lv100.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two broad blue and cream book-shaped steps with a green sprig leaning across the upper step. One amber bookmark connects the books. A compact ascending silhouette without numbers.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `lv150.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: lv150.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Three short cream book-shaped steps with blue covers and a small green plant growing beside the highest step. Keep only three broad leaves; let the stepped books and plant define the outline.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `lv200.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: lv200.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A compact stack of three blue and violet books, a cream open notebook on top and one amber bookmark curling to the left. A broad green leaf rests along the right side. The silhouette comes from the uneven stack.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `lv300.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: lv300.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book atop two blue and violet books, with a small green branch of three broad leaves rising at one side. One warm amber page corner adds emphasis. Balanced overlapping forms, no enclosed badge frame.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `lv500.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: lv500.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book at the top of three compact blue and violet book steps, with a short amber bookmark flowing down one side and a broad green sprig on the other. A complete learning-growth composition with generous gaps, no tower of tiny objects.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## A — Kỹ năng, thời gian, cộng đồng và milestone

### `moon.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: moon.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A small quietly attentive owl perched on the corner of a closed blue book, with a cream face, muted violet wings and two small dark eyes. A simple amber crescent sits close behind its head. The owl, moon and book define the silhouette; mature friendly editorial illustration, no oversized glossy eyes or anime styling.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `early-bird.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: early-bird.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A small warm amber songbird perched on the edge of an open cream notebook with a blue cover. One broad rising-sun semicircle peeks behind the book. The bird head, tail and open pages create the shape. Small dot eye, no exaggerated mascot expression.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `speed-demon.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: speed-demon.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A compact blue stopwatch angled slightly, with a cream dial, one broad amber hand and one short amber motion mark integrated beside it. The top button and motion mark define the silhouette. No numerals, electric effects or aggressive styling.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `grammar-guardian.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: grammar-guardian.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Three broad cream sentence strips arranged at offset angles, secured by one blue paper clip with a large green checkmark across the front. The paper edges and clip form the outline. No letters, sword or shield.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `culture-explorer.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: culture-explorer.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A small blue globe with cream land shapes simplified into two broad regions, resting on a short amber stand. One green leaf overlaps the lower edge. The round globe and angled stand create a relaxed asymmetrical silhouette, no enclosing border.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `writing-wizard.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: writing-wizard.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A blue fountain pen resting diagonally across a folded cream writing sheet, one amber pen nib visible. Show two broad abstract sentence bars only. The pen and folded paper edges define the silhouette, no magic wand or spell effects.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `listening-legend.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: listening-legend.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A pair of rounded blue headphones around one cream speech bubble, with three broad amber waveform bars inside it. The headband arc and short bubble tail form the outline. Comfortable and focused, no neon, musical performance or circular backing.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `social-butterfly.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: social-butterfly.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two rounded overlapping speech bubbles, one blue and one soft coral, with a single cream heart in the front bubble. Their offset tails create an open asymmetric silhouette. Friendly conversation through simple shapes, no faces or tiny figures.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `conversation-champion.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: conversation-champion.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two rounded blue and cream speech bubbles of different sizes, a small amber microphone capsule nestled between their lower edges. The offset bubble tails and capsule create a natural outline. A language conversation symbol, no tournament crest.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `feedback-friend.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: feedback-friend.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A rounded cream speech bubble with a broad green checkmark, held visually by a small blue pencil angled against its lower-right edge. The pencil and bubble tail define the silhouette. Helpful and approachable, no decorative hearts or confetti.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `challenge-crusher.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: challenge-crusher.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A cream checklist clipped to a blue board, with two broad green checkmarks and one amber pencil leaning diagonally beside it. The clip and pencil extend the silhouette. A daily-learning task achievement, no target, weapon or exploding shapes.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `milestone-maker.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: milestone-maker.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Three broad cream and blue steps with a small amber flag on the highest one. The flag is a simple rounded pennant on a short sturdy stem. The rising steps create the outline; no mountain scenery or surrounding medal.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `comeback-king.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: comeback-king.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open blue notebook with a short amber return arrow curving around its left edge and one fresh green leaf tucked beside the page. The arrow and page corners form an open silhouette. Welcoming return to learning, no crown or royal imagery.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B. 33 asset mới — bổ sung vào bộ badge

Các tên file dưới đây là mới. Chỉ nhóm XP đã có achievement tương ứng trong seed; các nhóm còn lại cần thêm hoặc nối logic mở khóa. Các mốc là đề xuất sản phẩm.

| Nhóm | Asset / mốc | Trạng thái |
|---|---|---|
| XP | hunter / warrior / champion / legend: 500 / 2.000 / 10.000 / 50.000 XP | Có seed; thêm ảnh và mapping |
| Game | starter / adept / champion: 1 / 25 / 100 game hợp lệ | Có stat/evaluator/hook; thêm seed |
| Ôn từ | starter / keeper: 10 / 100 từ khác nhau đã ôn | Có `vocab_reviewed`; thêm seed |
| News quiz | starter / explorer / scholar: 1 / 10 / 50 bài báo khác nhau | Thêm thống kê, evaluator, hook và seed |
| Book quiz | starter / explorer / scholar: 1 / 10 / 50 phần sách khác nhau | Chỉ ghi nhận quiz phần sách, không coi là đọc xong sách |
| Ôn lỗi | reviewer / keeper: 10 / 50 lỗi khác nhau đã ôn | Dựa vào review; chưa khẳng định sửa đúng lỗi |
| Podcast / video | explorer / regular: 5 / 25 nội dung khác nhau | Cần chốt cách xác nhận hoạt động và nối badge |
| IELTS practice | starter / regular / scholar: 1 / 5 / 20 bài luyện đã chấm | Cần nối kết quả hợp lệ; không coi là chứng chỉ chính thức |
| CEFR | A1 / A2 / B1 / B2 / C1 / C2 | Nối certified level; không dùng mức tự chọn |
| Event | Tết / summer / Halloween | Ảnh chuẩn bị; chưa có điều kiện event |

## B — XP

### `xp-hunter.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: xp-hunter.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
One small amber four-point progress mark resting against an open cream notebook with a blue cover. Keep the progress mark simple and matte, the book pages forming the lower silhouette.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `xp-warrior.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: xp-warrior.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two offset cream-and-blue notebook pages with one amber four-point progress mark overlapping the upper-right edge. One broad page fold, no separate decorative backing.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `xp-champion.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: xp-champion.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A compact blue notebook and violet book stacked at a slight offset, with one amber four-point progress mark placed at the join. The book corners and mark form the silhouette.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `xp-legend.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: xp-legend.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book over two compact blue book spines, with one substantial matte amber four-point progress mark near the right page. A short green sprig balances the left edge. No rays, gem, crown or treasure-like treatment.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — Game

### `game-starter.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: game-starter.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A simple rounded blue game controller with a cream cross-shaped control and two amber buttons. One small cream vocabulary card is tucked behind its top edge. The controller grips and card corner form the silhouette. Friendly educational play, no gamer lighting or rank emblem.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `game-adept.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: game-adept.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A rounded blue and violet controller partly overlapping two cream vocabulary cards, with one amber button and a simple cross control. Fan the cards gently so their corners create an offset outline. No screen, character or esports decoration.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `game-champion.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: game-champion.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A rounded blue controller with cream controls, leaning against a small warm amber classroom trophy cup. One vocabulary card peeks between them. Let the handles, grips and card form the silhouette; compact, understated, no esports crest.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — Ôn từ

### `review-starter.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: review-starter.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
One cream flashcard with blue corners, wrapped loosely by a short amber return arrow that follows its left and lower edge. The arrow remains open at the top. Let the card and arrow define the silhouette, no circular badge backing.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `review-keeper.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: review-keeper.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Three cream flashcards fanned from a blue holder, with one broad amber return arrow curving along the lower-right side. The card fan and open arrow create the outline. No letters, glitter or enclosing ring.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — Quiz tin tức

### `news-starter.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: news-starter.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A single folded cream newspaper with a blue header block, one small amber picture block and two broad abstract lines. The folded edge and slightly raised top corner define the silhouette. No readable text or app logo.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `news-explorer.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: news-explorer.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two folded cream newspaper sheets, one leaning behind the other, a blue top tab and one amber picture block on the front. The offset sheets form the outline. No readable text or decorative medal.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `news-scholar.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: news-scholar.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A folded cream newspaper resting against a closed blue notebook, with one amber pencil held diagonally along the lower edge. Two broad sentence bars on the newspaper, no writing. The objects create a low open silhouette.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — Quiz sách

### `reading-starter.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: reading-starter.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A closed blue storybook with a thick cream page block and one amber bookmark protruding gently from the top. A softly curved cover corner creates a familiar free-standing book silhouette. No cover lettering.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `reading-explorer.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: reading-explorer.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream storybook with a blue cover, one page corner curling outward and an amber bookmark draping below. The spread pages and curved bookmark form the shape. No text or miniature scenery on the pages.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `reading-scholar.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: reading-scholar.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream storybook on top of a closed violet book, with a pair of simple blue reading glasses resting along the lower edge. The book corners and glasses give an irregular outline. Bold simple glasses, no thin fragile linework.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — Ôn lỗi

### `mistake-reviewer.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: mistake-reviewer.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A cream notebook page with two broad blue sentence bars, one amber return arrow and a small blue eraser leaning against the lower corner. The folded page and eraser form the silhouette. No red crosses or claim of perfect correction.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `mistake-keeper.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: mistake-keeper.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two overlapping cream notebook pages with blue binding, a broad amber return arrow following one side, and a small blue eraser tucked at the base. Offset pages and arrow define the outline. No readable text, score or certification seal.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — Podcast và video

### `podcast-explorer.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: podcast-explorer.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Rounded blue headphones hanging loosely around a small cream upright audio capsule, with one amber accent on an ear pad. The headband and capsule form a soft elongated silhouette. No broadcast rays, waveform clutter or neon.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `podcast-regular.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: podcast-regular.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Rounded blue and violet headphones wrapped around one cream transcript card, with three broad amber waveform bars on the card. The card corner and headphone arch define the silhouette. No text or surrounding ring.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `video-explorer.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: video-explorer.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
One small cream video window with a blue lower edge and a broad amber play triangle, tilted very slightly. One blue notebook corner peeks from behind it. The offset window and notebook define the outline; no platform logo.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `video-regular.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: video-regular.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A small blue video window with a cream center and amber play triangle, overlapping two cream learning-note cards. Keep the cards broad and slightly offset. The outer shape comes from the window and card corners, no TV scenery or glowing screen.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — IELTS practice

### `ielts-practice-starter.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: ielts-practice-starter.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A cream practice-exam sheet with a blue folded corner and one amber pencil resting along its edge. Two broad blue answer bars, no writing. The paper and pencil form an understated study badge with no official seal.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `ielts-practice-regular.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: ielts-practice-regular.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A blue clipboard holding a cream exam sheet with two broad answer bars, one green checkmark and a short amber pencil at the bottom. Let the clip and pencil form the outline. No band score, IELTS lettering or official logo.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `ielts-practice-scholar.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: ielts-practice-scholar.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two cream exam sheets beside a closed violet notebook, with a blue pencil across their base and one broad green checkmark on the front sheet. A quiet scholarly composition with an offset silhouette. No diploma, official seal or band score.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — CEFR

### `cefr-a1.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: cefr-a1.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A small green notebook slightly open with one cream page and a short amber bookmark. A simple green sprout sits beside the cover. The page and sprout form the silhouette; beginner learning progress.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `cefr-a2.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: cefr-a2.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream notebook with a green cover, two broad page shapes and a small three-leaf green sprig at the lower corner. One amber bookmark curves down. The leaves and pages define the outline.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `cefr-b1.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: cefr-b1.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
Two compact blue books with cream page blocks, one standing slightly open and one resting below. One amber bookmark protrudes from the upper book. An approachable asymmetrical stack.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `cefr-b2.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: cefr-b2.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book with a blue cover atop a closed blue notebook, a blue pen resting diagonally along one edge. One amber bookmark connects the composition. Let the pen and page corners form the outline.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `cefr-c1.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: cefr-c1.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book with a violet cover and a second violet book behind it, with one green sprig of three broad leaves. An amber bookmark drapes from the front. Clear overlapping scholarly objects, no frame.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `cefr-c2.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: cefr-c2.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream book resting on two compact violet books, one simple blue reading-glasses shape across the base and an amber bookmark curling outward. A confident mature study illustration. No crown, rank diamond or official certification seal.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## B — Seasonal / event

### `event-tet.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: event-tet.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
One warm red paper lantern with a broad amber tassel, nestled beside a blue notebook and a single simple yellow apricot blossom. The lantern, tassel and blossom define a festive irregular silhouette. No writing, zodiac animal, gold filigree or firework effects.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `event-summer.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: event-summer.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
An open cream notebook with a blue cover, a small amber sun semicircle above one page and one broad green leaf leaning from the side. A relaxed summer-learning silhouette, no beach scene, sunglasses face or glitter.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

### `event-halloween.png`

```text
Create ONE finished illustration badge for LexiLingo, a modern language-learning
app. Asset filename: event-halloween.png (metadata only; do not draw the filename).

ART DIRECTION: a thoughtfully drawn educational achievement illustration,
with a free-form silhouette determined by the objects themselves. Rounded
confident contours, a consistent medium dark-ink outline, broad matte color
areas, and a few carefully chosen shapes. Use the visual clarity and finish
of the app's rank icons, without borrowing their diamond, shield or crest.
If a rank reference is attached, use it ONLY for drawing quality, line
consistency and economy of detail. Invent the silhouette for this subject.

SUBJECT AND COMPOSITION:
A small softly rounded orange pumpkin resting beside a closed violet storybook, with one cream crescent tucked close to its upper edge. The stem, book corner and crescent form a compact playful outline. No witch character, face, spooky scenery or magical effects.

Use 3–5 coordinated colors from the subject palette: blue #137FEC, warm
cream, muted amber, green, violet or soft coral as specified. Not every
color belongs in every image. Keep one main object or connected object
group and at most two supporting accents. Natural slight asymmetry is
welcome. Give overlapping parts a clear hierarchy and breathing room.
Use solid fills; at most one flat darker shape to clarify an overlap.
No airbrushed gradients, glossy material, simulated lighting or texture.
Keep small eyes, page marks and controls restrained where the subject
requires them. This should feel personally art-directed, calm and warm.

The objects form the complete badge outline. Do not put them inside a
standard shield, central diamond, medal, circle, tile or decorative frame.
Do not add wings, crowns, weapons, gem rims, rarity armor, fantasy scenery,
anime styling, huge mascot eyes, neon glow, bloom, particle clouds,
confetti, sparkle sprays, gold filigree, plastic 3D or stock game-loot art.
No text, letters, numbers, logo, watermark or cast shadow outside the art.

One centered asset on a square 1024 x 1024 canvas, all artwork contained
within the central 80% with balanced clear margins. Keep a consistent
visual weight across the collection and readable shapes at 48–64 px.
Export one isolated PNG RGBA with genuine transparent alpha outside the
object silhouettes and in open gaps. No solid backdrop, checkerboard,
mockup, multiple variants or contact sheet.
```

## C. Ghi chú đối chiếu chức năng


Rà soát mã nguồn ngày **14/12/2026**. Đây là trạng thái implementation và seed trong repository, không phải kiểm kê database production. Có ảnh hoặc có tên trigger chưa đồng nghĩa với việc người dùng đã mở khóa được badge.

### Trạng thái hiện tại

- `scripts/backfill_achievements.py` có **48 achievement**, gồm **33 hiện công khai và 15 ẩn theo seed**. Trong 15 badge ẩn, 11 badge thiếu thống kê/điều kiện thực thi; 4 badge còn lại là các mốc dài hạn `year_legend`, `xp_legend`, `level_300`, `level_500`.
- Lesson, streak, vocabulary, perfect score, course, XP, numeric level và daily challenge đã có truy vấn thống kê và evaluator. Có các hook kiểm tra tại lesson complete, vocab review, streak update, game complete và challenge claim. Đây là cơ sở để ưu tiên asset cho các nhóm này.
- **Game:** có `GameSession`, thống kê `games_completed`, evaluator và hook `game_complete`, nhưng chưa có achievement `game_complete` trong seed. Đây là nhóm mới ít thiếu hạ tầng nhất.
- **XP:** `xp_hunter`, `xp_warrior`, `xp_champion`, `xp_legend` đã có trong seed ở mốc **500 / 2.000 / 10.000 / 50.000 XP**, nhưng chưa có ảnh riêng trong mapper Flutter và `BADGE_FILES` backend. Đây là bổ sung asset cho achievement hiện hữu.
- **Voice:** seed có `voice_beginner` (10 lượt) và `voice_talent` (100 lượt). Checker đếm tổng speaking attempts từ `SkillDailyStat`, không phải số cuộc hội thoại hay số câu phát âm đạt chuẩn. Flutter ghi evidence từ luyện phát âm; màn hình Achievements gọi check-all, nhưng chưa thấy hook backend `voice_practice` tại nơi nhận evidence. Không cam kết thông báo mở khóa ngay sau mỗi lượt nói.
- **Pronunciation:** `pronunciation_master` có mapping ảnh trong Flutter nhưng không có achievement tương ứng trong seed. Muốn badge “phát âm tốt” phải định nghĩa ngưỡng chất lượng và lưu bằng chứng đủ tin cậy, tránh dùng số lượt nói để gọi là mastery.
- **Chưa hoạt động:** `night_owl`, `early_bird`, `speed_demon`, `grammar_guardian`, `culture_explorer`, `writing_wizard`, `listening_legend`, `social_butterfly`, `conversation_champion`, `feedback_friend`, `comeback_king`. Checker còn trả 0 cho các thống kê liên quan hoặc luôn trả False cho comeback; seed đang ẩn chúng. Prompt ở phần A cho phép chuẩn bị ảnh, không có nghĩa đã có chức năng mở khóa.
- **Seed dev khác seed backfill:** `app/core/sample_data_catalog.py` dùng `lessons_completed`, `streak_days`, `vocab_count`, `following_count`; checker không có evaluator cho các tên này. `/admin/seed` đi qua catalog đó. Cần thống nhất trước khi dùng seed dev để nghiệm thu badge.

### Danh sách nên thêm, theo mức sẵn sàng

Các mốc dưới đây là **đề xuất sản phẩm**, trừ mốc XP đã có trong seed. Chưa bổ sung seed, mapper hay logic mở khóa trong lần chỉnh tài liệu này.

| Ưu tiên | Nhóm badge | Mốc đề xuất | Cơ sở chức năng và việc còn thiếu |
|---|---|---|---|
| P0 | XP Hunter → Legend | 500 / 2.000 / 10.000 / 50.000 XP, giữ nguyên seed | Tạo 4 ảnh và nối cả mapper Flutter lẫn `BADGE_FILES` backend. |
| P1 | Game Starter / Adept / Champion | 1 / 25 / 100 game hợp lệ | Dùng `game_complete`; thêm seed và ảnh. Giữ tiêu chí hiện tại: session đã hoàn thành và `xp_awarded=True`; cần kiểm tra ý nghĩa trường này trước khi coi mọi lượt chơi xong đều được đếm. |
| P1 | Review Starter / Keeper | Ôn 10 / 100 từ khác nhau | Dùng `vocab_reviewed`; thống kê hiện đếm **số từ có total_reviews > 0**, không phải tổng lượt ôn. Thêm seed và ảnh, không trùng nhóm vocab mastered. |
| P2 | News Explorer | Hoàn thành quiz của 1 / 10 / 50 bài báo khác nhau | `/content-quiz/complete` chấm phía server, lưu `ContentQuizAttempt`; bổ sung stat, evaluator, trigger và seed. Deduplicate theo bài báo, tránh đếm nhiều quiz/excerpt của cùng bài. |
| P2 | Reading Explorer | Hoàn thành quiz của 1 / 10 / 50 phần sách khác nhau | Tận dụng book quiz và attempt phía server; thêm định danh nội dung ổn định, stat, trigger và seed. Không đặt tên “đọc xong sách” vì quiz một phần chưa chứng minh hoàn thành cả cuốn. |
| P2 | CEFR Certified | Theo cấp đạt được trong kỳ thi | `level_exam.py` lưu kết quả và cập nhật certified level; thêm điều kiện và hook achievement. Không cấp theo mức người dùng tự chọn hoặc working level chưa được xác nhận. Dùng bộ ảnh CEFR ở phần B. |
| P2 | Mistake Reviewer | Ôn lại 10 / 50 lỗi khác nhau | Có `MistakeNotebookEntry.review_count` và endpoint review; thêm stat, trigger và seed. Đây là “đã ôn lỗi”, chưa chứng minh “đã sửa đúng lỗi”; không dùng nhãn mastery. |
| Sau | Podcast / Video Explorer | 5 / 25 nội dung khác nhau có hoạt động được ghi nhận | Có XP ledger theo nguồn và duration do client báo; chưa có evaluator badge. Cần thống nhất điều kiện hoạt động hợp lệ, dedupe theo episode/video và loại bản ghi rỗng. Không dùng tổng phút này để chứng nhận kỹ năng nghe. |
| Sau | IELTS Practice | Hoàn tất bài luyện được chấm | Có `IeltsAttempt` và `IeltsGrading`; phải tách bài đang xử lý, đã nộp và đã chấm. Badge chỉ ghi nhận luyện tập trong app, không coi là chứng chỉ IELTS chính thức. |

Ưu tiên tạo ảnh **XP + game + review** trước. Với kỹ năng và hội thoại, nối tracking vào badge hiện có trước khi thêm tên mới. Không cần tạo thêm bộ league rank vì app đã có 8 rank riêng.

### Kiểm tra chức năng trước khi công bố badge mới

- Hành động thật phải lưu được dữ liệu, chạm ngưỡng mới mở khóa; kiểm tra cả ngay dưới ngưỡng và đúng ngưỡng.
- Chỉ đếm hoạt động của người dùng hiện tại. Gửi lại cùng completion hoặc gọi check-all nhiều lần không tạo thêm unlock, XP hay gems.
- Kiểm tra đường đi từ màn hình chức năng → API → thống kê → evaluator → unlock → ảnh đúng trong UI. Test evaluator với dữ liệu giả chưa đủ chứng minh luồng thật hoạt động.
- Xác định badge mở ngay sau hành động hay chỉ sau khi vào Achievements. Thống kê có cập nhật nhưng thiếu hook vẫn có thể khiến thông báo đến muộn.
- Nghiệm thu seed, slug, condition type, rarity, reward, ảnh local/CDN và bản dịch cùng nhau. Mức chi tiết theo cấp trong prompt là hướng hình ảnh đề xuất; cần chốt theo rarity dữ liệu trước khi phát hành.

**Giới hạn kiểm chứng lần rà soát này:** đã kiểm tra tĩnh seed, mapper, route, thống kê và evaluator; đối chiếu được các số lượng nêu trên. Chưa xác nhận luồng chạy thật trên app/database. Đã thử chạy nhóm pytest achievement nhưng bị chặn ngay lúc import cấu hình (`ALLOWED_HOSTS` sai định dạng và `LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT` rỗng); chưa có kết quả test pass và chưa sửa cấu hình trong tác vụ này.

### Đã triển khai (16/12/2026)

30 achievement mới nằm ở `backend-service/app/core/achievement_catalog.py`, theo các mốc đề xuất ở bảng trên (Podcast/Video đếm số nội dung khác nhau, IELTS đếm bài đã chấm). Thêm ngoài bảng: ba badge Event theo khung ngày, và `pronunciation_master` đặt tên "Tireless Speaker" vì chỉ đếm số lượt nói. Các dòng phía trên ghi "chưa có" là trạng thái ngày 14/12.

## D. Kiểm kê và nghiệm thu hình ảnh

- Phần A: đủ **44/44 PNG cũ**, kể cả `streak14.png` và `pronunciation-pro.png`.
- Phần B: **33 PNG mới** = 4 XP + 3 game + 2 ôn từ + 3 news + 3 reading + 2 ôn lỗi + 2 podcast + 2 video + 3 IELTS practice + 6 CEFR + 3 event.
- Tổng cộng **77 prompt riêng**, mỗi prompt mô tả một bố cục cụ thể, không dùng khung rank làm nền.
- Nhìn cả bộ ở cùng kích thước: cùng chất nét, mức chi tiết và độ ấm bảng màu; nhưng sách, tai nghe, cú, tờ lịch và speech bubble phải tạo các silhouette khác nhau.
- Kiểm tra biểu tượng chính nhận ra ở 48/64 px; chi tiết phụ không lấn át chủ đề hoặc thành các đốm nhỏ vô nghĩa.
- Loại ảnh thêm glow, hiệu ứng kim loại, 3D nhựa bóng, gem/crown/wings ngoài yêu cầu, đối xứng trang trí hoặc đường nét lem không chủ đích.
- Kiểm tra nền alpha trên cả light và dark mode, không nền caro giả, quầng trắng hay khoảng rỗng bị bít.
- Các hình ảnh mới cần được duyệt sau khi generate; không coi việc đã sửa prompt là bằng chứng ảnh đầu ra chắc chắn đạt yêu cầu.
