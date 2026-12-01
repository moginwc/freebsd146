#!/bin/tcsh

# now_time: 現在の時刻
set now_time = `date "+%H:%M:%S"`
echo "現在の時刻: ${now_time}"

# 端末のバックスペース設定
stty erase ^H

# ----------------------------
# 対話形式でパラメータ入力
# ----------------------------
echo -n "録音開始時刻 (HH:MM) を入力してください: "
set exec_time = $<

echo -n "録音分数 (分) を入力してください: "
set duration = $<

# ----------------------------
# 秒単位に変換して sleep
# ----------------------------
# target: 実行予定時刻のUNIX秒
# now: 現在のUNIX秒
set target = `date -j -f "%H:%M:%S" "${exec_time}:00" "+%s"`
set now    = `date "+%s"`

# 過去時刻なら翌日にずらす
if ($target <= $now) then
    @ target += 86400
endif

# 待機秒数
while (1)
    set now = `date "+%s"`
    @ sleep_sec = $target - $now

    if ($sleep_sec <= 0) then
        break
    endif

    printf "\r開始まで残り %5d 秒" $sleep_sec
    sleep 1
end
echo ""

# ----------------------------
# 録音実行
# ----------------------------
set now_time = `date "+%H:%M:%S"`
echo "録音開始: $now_time"
set filename = "rec_`date "+%Y%m%d_%H%M"`.mp4"

# 録音
set START = `date +%s.%N` ; \
ffmpeg \
  -f oss -i /dev/dsp0 \
  -f lavfi -i color=color=black:size=640x240 \
  -filter_complex "\
    [0:a]showwaves=s=640x120:mode=line:rate=25:colors=lime[wave]; \
    [1:v][wave]overlay=0:H/2, \
    drawtext=fontfile=/usr/local/share/fonts/ipa/ipag.otf: \
      text='%{pts\:localtime\:$START}':fontsize=32:fontcolor=white:x=48:y=48\
  " \
  -c:v libx264 -c:a aac \
  -t `expr $duration \* 60` \
  "$HOME/$filename"

set now_time = `date "+%H:%M:%S"`
echo "録音終了: $now_time"

# おわり
echo ""
echo -n "何かキーを押してください."
stty -icanon -echo ; dd bs=1 count=1 >& /dev/null
