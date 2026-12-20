"""Compile the A8 Star reference portrait and A87 prototype sidebar icons."""
from PIL import Image, ImageDraw, ImageFont, ImageOps

from build_a87n_cameo import (
    CANVAS, FONT_CN, FONT_NUM, LABEL_RGB, LABEL_TOP, MOD, ROOT, SIZE_CN,
    SIZE_NUM, TEXT_RGB, find_asset, quantize, write_shp_frames,
)


def main(only=None):
    raw = find_asset("cameo.pal")
    palette = [tuple(c * 4 for c in raw[i:i + 3]) for i in range(0, 768, 3)]
    latin = ImageFont.truetype(FONT_NUM, SIZE_NUM)
    chinese = ImageFont.truetype(FONT_CN, SIZE_CN)
    for unit, label, icon, fraction in (
        ("a87deso", "明星", "a87dicon", 1),
        ("a87proto", "原型", "a87picon", 1),
    ):
        if only and unit != only:
            continue
        prefix = "A8" if unit == "a87deso" else "A87"
        if unit == "a87deso":
            source = ROOT / "漫画/ref/8641bb13632762d0211e20b5e6ec08fa503dc6c2.jpg"
            with Image.open(source) as frame:
                sprite = frame.crop((0, 0, 1800, 1050)).convert("RGBA")
        else:
            with Image.open(ROOT/'漫画/ref/a87_基础.png') as frame:
                # Keep the face, feelers and segmented body within the 60px cameo.
                sprite=frame.crop((74,181,834,743)).convert('RGBA')
                # Exclude the speech bubble above the back, preserving both feelers.
                sprite.paste('white',(246,0,sprite.width,45))
                sprite.paste('white',(380,45,sprite.width,90))
        bust = sprite.crop((0, 0, sprite.width, round(sprite.height * fraction)))
        bust = ImageOps.contain(bust, (CANVAS[0], LABEL_TOP - 1), Image.Resampling.LANCZOS)
        image = Image.new("RGBA", CANVAS, (55, 64, 75, 255))
        if unit == "a87proto":
            image.paste('white', (0, 0, CANVAS[0], LABEL_TOP))
        image.alpha_composite(bust, ((image.width - bust.width) // 2, LABEL_TOP - bust.height))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, LABEL_TOP, image.width - 1, image.height - 1), fill=LABEL_RGB)
        x = (image.width - latin.getlength(prefix) - chinese.getlength(label)) / 2
        baseline = image.height - 2
        draw.text((x, baseline), prefix, font=latin, anchor="ls", fill=TEXT_RGB)
        draw.text((x + latin.getlength(prefix), baseline), label, font=chinese,
                  anchor="ls", fill=TEXT_RGB)
        write_shp_frames(MOD / f"{icon}.shp", *CANVAS, [quantize(image, palette)], palette)


if __name__ == "__main__":
    main()
