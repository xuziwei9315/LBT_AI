# 講給 AI 聽：模擬觀眾影片

「講給 AI 聽」畫面右半邊會循環播放 `audience.mp4`（2026-12-02 Meeting 決定：擬真觀眾、AI 生成、幾秒鐘重複播放、不用互動）。
**這個檔案還沒放**；沒有檔案時，畫面自動改用原本的課堂插畫，功能都正常。

## 規格

- 檔名：`audience.mp4`（放在這個資料夾，就是 `app/static/media/audience.mp4`）
- 內容：教室裡坐著幾位學生，看著前方（鏡頭）專心聽講；偶爾點頭、寫筆記、眨眼。**不要有人說話或明顯的大動作**（循環播放時會很突兀）
- 長度 5～10 秒，**頭尾畫面接得起來**（循環時不跳）；不需要聲音（播放時一律靜音）
- 橫式 16:9，1280×720 即可；H.264 編碼的 MP4，檔案最好小於 5 MB（受試者每次進來都要下載）
- 畫面下方約 1/4 會被題目字幕蓋住，人物的臉不要放在最下面

## AI 生成的提示詞範例（Veo、Sora、Kling、Runway 等影片生成工具）

> A realistic, softly lit university classroom, seen from the lecturer's position at the front. Six to eight students sit at desks facing the camera, attentively listening. Subtle natural movements only: small nods, blinking, one student writing notes, another resting chin on hand. Static camera, no one speaking, calm atmosphere, 16:9, seamless loop, 8 seconds.

中文版：

> 從講台往前看的大學教室，光線柔和、寫實風格。六到八位學生坐在桌前面向鏡頭，專心聽講。只有自然的小動作：輕輕點頭、眨眼、一位在寫筆記、一位托著下巴。鏡頭固定不動，沒有人說話，氣氛安靜，16:9，可無縫循環，8 秒。

注意：生成的人物不要像真實存在的特定人物；使用的工具要確認可以用在研究與公開展示（授權條款）。
