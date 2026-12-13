import test from 'node:test';
import assert from 'node:assert/strict';
import {
  cleanChapterTitle,
  formatChapterDisplayText,
  formatChapterLabel,
} from './chapterTitle.ts';

test('cleanChapterTitle converts POS361 ALL-CAPS chapter headings to Vietnamese sentence case with proper nouns', () => {
  assert.equal(
    formatChapterLabel(
      1,
      'CHƯƠNG 1: KHÁI NIỆM, ĐỐI TƯỢNG, PHƯƠNG PHÁP NGHIÊN CỨU VÀ Ý NGHĨA HỌC TẬP MÔN TƯ TƯỞNG HỒ CHÍ MINH',
    ),
    'Chương 1: Khái niệm, đối tượng, phương pháp nghiên cứu và ý nghĩa học tập môn Tư tưởng Hồ Chí Minh',
  );
  assert.equal(
    formatChapterLabel(2, 'CHƯƠNG 2: CƠ SỞ, QUÁ TRÌNH HÌNH THÀNH VÀ PHÁT TRIỂN TƯ TƯỞNG HỒ CHÍ MINH'),
    'Chương 2: Cơ sở, quá trình hình thành và phát triển tư tưởng Hồ Chí Minh',
  );
  assert.equal(
    formatChapterLabel(3, 'CHƯƠNG 3: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐỘC LẬP DÂN TỘC VÀ CHỦ NGHĨA XÃ HỘI'),
    'Chương 3: Tư tưởng Hồ Chí Minh về độc lập dân tộc và chủ nghĩa xã hội',
  );
  assert.equal(
    formatChapterLabel(
      4,
      'CHƯƠNG 4: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẢNG CỘNG SẢN VIỆT NAM VÀ NHÀ NƯỚC CỦA NHÂN DÂN, DO NHÂN DÂN, VÌ NHÂN DÂN',
    ),
    'Chương 4: Tư tưởng Hồ Chí Minh về Đảng Cộng sản Việt Nam và Nhà nước của nhân dân, do nhân dân, vì nhân dân',
  );
  assert.equal(
    formatChapterLabel(5, 'CHƯƠNG 5: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẠI ĐOÀN KẾT TOÀN DÂN TỘC VÀ ĐOÀN KẾT QUỐC TẾ'),
    'Chương 5: Tư tưởng Hồ Chí Minh về đại đoàn kết toàn dân tộc và đoàn kết quốc tế',
  );
});

test('cleanChapterTitle strips duplicate chapter prefixes and preserves already mixed-case titles', () => {
  assert.equal(
    cleanChapterTitle('Chương 1: CHƯƠNG 1: KHÁI NIỆM VÀ PHƯƠNG PHÁP NGHIÊN CỨU'),
    'Khái niệm và phương pháp nghiên cứu',
  );
  assert.equal(
    cleanChapterTitle('Chương 2: Độ phức tạp thuật toán & Cây AVL'),
    'Độ phức tạp thuật toán & Cây AVL',
  );
  assert.equal(
    cleanChapterTitle('CHƯƠNG 3: THIẾT KẾ API REST VỚI SQL VÀ JWT'),
    'Thiết kế API REST với SQL và JWT',
  );
});

test('formatChapterDisplayText deduplicates stored weakness summary and study plan titles', () => {
  assert.equal(
    formatChapterDisplayText(
      'Phát hiện 1 phần cần củng cố (Chương 1: CHƯƠNG 1: KHÁI NIỆM, ĐỐI TƯỢNG, PHƯƠNG PHÁP NGHIÊN CỨU VÀ Ý NGHĨA HỌC TẬP MÔN TƯ TƯỞNG HỒ CHÍ MINH). Gợi ý ôn lại.',
    ),
    'Phát hiện 1 phần cần củng cố (Chương 1: Khái niệm, đối tượng, phương pháp nghiên cứu và ý nghĩa học tập môn Tư tưởng Hồ Chí Minh). Gợi ý ôn lại.',
  );
  assert.equal(
    formatChapterDisplayText(
      '[Ưu tiên ôn bù] Tư tưởng Hồ Chí Minh: Chương 1: CHƯƠNG 1: KHÁI NIỆM, ĐỐI TƯỢNG',
    ),
    '[Ưu tiên ôn bù] Tư tưởng Hồ Chí Minh: Chương 1: Khái niệm, đối tượng',
  );
});
