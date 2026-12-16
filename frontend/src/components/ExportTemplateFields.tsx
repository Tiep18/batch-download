import { Input, InputNumber } from 'antd';
import type { ExportTemplate } from '../types';

interface ExportTemplateFieldsProps {
  idPrefix: string;
  value: ExportTemplate;
  onChange: (next: ExportTemplate) => void;
  disabled?: boolean;
}

export function ExportTemplateFields({
  idPrefix,
  value,
  onChange,
  disabled = false,
}: ExportTemplateFieldsProps) {
  return (
    <>
      <div className="field-group">
        <label className="field-label" htmlFor={`${idPrefix}-comment`}>
          Comment mặc định
        </label>
        <Input.TextArea
          id={`${idPrefix}-comment`}
          rows={2}
          disabled={disabled}
          value={value.default_comment}
          onChange={(e) => onChange({ ...value, default_comment: e.target.value })}
          placeholder="Ví dụ: Link sản phẩm ở bình luận ghim..."
        />
      </div>

      <div className="field-group">
        <label className="field-label" htmlFor={`${idPrefix}-desc-suffix`}>
          Hậu tố mô tả
        </label>
        <Input.TextArea
          id={`${idPrefix}-desc-suffix`}
          rows={2}
          disabled={disabled}
          value={value.description_suffix}
          onChange={(e) => onChange({ ...value, description_suffix: e.target.value })}
          placeholder="Ví dụ: Theo dõi kênh để xem thêm clip mới!"
        />
      </div>

      <div className="form-two-col">
        <div className="field-group">
          <label className="field-label" htmlFor={`${idPrefix}-extra-tags`}>
            Tag bổ sung
          </label>
          <Input
            id={`${idPrefix}-extra-tags`}
            disabled={disabled}
            value={value.extra_tags}
            onChange={(e) => onChange({ ...value, extra_tags: e.target.value })}
            placeholder="Ví dụ: #affiliate, #review"
          />
          <span className="field-hint">Phân cách bằng dấu phẩy hoặc khoảng trắng kèm #.</span>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor={`${idPrefix}-max-duration`}>
            Thời lượng tối đa (giây)
          </label>
          <InputNumber
            id={`${idPrefix}-max-duration`}
            min={1}
            max={86400}
            precision={0}
            disabled={disabled}
            style={{ width: '100%' }}
            value={value.max_duration_seconds}
            onChange={(val) =>
              onChange({
                ...value,
                max_duration_seconds:
                  typeof val === 'number' && Number.isFinite(val) ? Math.trunc(val) : null,
              })
            }
            placeholder="Ví dụ: 60 (để trống nếu không giới hạn)"
          />
          <span className="field-hint">
            Video dài hơn ngưỡng này sẽ được chuyển sang sheet Skipped khi xuất Excel.
          </span>
        </div>
      </div>
    </>
  );
}
