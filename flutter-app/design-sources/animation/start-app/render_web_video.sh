#!/usr/bin/env bash
# Turns assets/loading/splash-*.json into the videos and stills of web/splash/, named by content
# because they are cached forever; put the printed names into web/splash.js.
# Run in an empty folder: bash render_web_video.sh <flutter-app folder>
# Needs Chrome, and downloads its tools: npm i playwright-core lottie-web ffmpeg-static
set -euo pipefail
APP=$1
FF=node_modules/ffmpeg-static/ffmpeg
cat > render.cjs <<'JS'
const {chromium} = require('playwright-core'), fs = require('fs');
const WORKERS = 4, FRAMES = 348;
(async () => {
  const browser = await chromium.launch({channel: 'chrome'});
  await Promise.all([['mobile', 1080, 1920], ['desktop', 1920, 1080]].flatMap(([name, width, height]) => {
    fs.mkdirSync('frames/' + name, {recursive: true});
    const animationData = JSON.parse(fs.readFileSync(`${process.argv[2]}/assets/loading/splash-${name}.json`));
    return Array.from({length: WORKERS}, async (_, worker) => {
      const page = await browser.newPage({viewport: {width, height}});
      await page.setContent('<body style="margin:0;background:#fff"><div id="stage" style="width:100vw;height:100vh"></div>');
      await page.addScriptTag({path: 'node_modules/lottie-web/build/player/lottie_light.min.js'});
      await page.evaluate((data) => {
        window.player = lottie.loadAnimation({container: stage, renderer: 'svg', autoplay: false, animationData: data});
      }, animationData);
      for (let f = worker; f < FRAMES; f += WORKERS) {
        await page.evaluate((frame) => player.goToAndStop(frame, true), f);
        await page.screenshot({path: `frames/${name}/${String(f).padStart(4, '0')}.png`});
      }
    });
  }));
  await browser.close();
})();
JS
node render.cjs "$APP"
mkdir -p out
# The key frame at 2.8 s is where web/splash.js loops back to.
COMMON="-pix_fmt yuv420p -colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv -an -force_key_frames 2.8 -movflags +faststart"
for spec in portrait:mobile:720:1280 landscape:desktop:1280:720; do
  IFS=: read -r out name w h <<<"$spec"
  input="-framerate 60 -i frames/$name/%04d.png"
  filter="scale=$w:$h:flags=lanczos:out_color_matrix=bt709:out_range=tv,fps=30"
  $FF -v error -y $input -vf "$filter" $COMMON -c:v libx264 -preset veryslow -tune animation -crf 28 "out/$out.h264.mp4" &
  $FF -v error -y $input -vf "$filter" $COMMON -c:v libaom-av1 -crf 38 -b:v 0 -cpu-used 4 -row-mt 1 -tiles 2x1 "out/$out.av1.mp4" &
  $FF -v error -y -i "frames/$name/0215.png" -vf "scale=$w:$h:flags=lanczos" -c:v libwebp -quality 82 "out/$out.still.webp" &
done
wait
mkdir -p "$APP/web/splash"
for file in out/*; do
  base=$(basename "$file")
  hashed="${base%%.*}.$(shasum -a 256 "$file" | cut -c1-12).${base##*.}"
  cp "$file" "$APP/web/splash/$hashed"
  echo "$base -> splash/$hashed"
done
