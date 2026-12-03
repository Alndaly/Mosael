import { FallbackImage } from "@/components/ui/fallback-image";
type BrandMarkProps = {
  size?: number;
  className?: string;
};

/** Mosael 应用图标。深浅色主题都用同一枚(浅色版):品牌只有一个样子(维护者 2026-12-03)。 */
export function BrandMark({ size = 22, className }: BrandMarkProps) {
  const dimensions = { width: size, height: size };
  const brandBase = `${import.meta.env.BASE_URL}brand`;

  return (
    <span className={className} style={dimensions} aria-hidden="true">
      {/* 品牌图标读不出来时画一个字母:比一枚破图图标体面,也仍然认得出这是谁。 */}
      <FallbackImage
        src={`${brandBase}/mosael-icon-light.png`}
        fallback={<span className="grid h-full w-full place-items-center text-[10px] font-bold">M</span>}
        alt=""
        draggable={false}
        className="block h-full w-full object-contain"
      />
    </span>
  );
}
