const { BASE_URL } = require("../../utils/config");

Page({
  data: {
    danceVideoPath: "",
    danceVideoName: "",
    musicAudioPath: "",
    referenceVideoPath: "",
    musicVolume: 1.2,
    sliderValue: 120,
    blurOthers: false,
    sourceLabel: "未选择",
    submitting: false,
    jobId: "",
    jobStatus: "",
    statusMessage: "",
    pollTimer: null,
    downloadUrl: ""
  },

  onUnload() {
    this.stopPolling();
  },

  pickDanceVideo() {
    wx.chooseMedia({
      count: 1,
      mediaType: ["video"],
      sourceType: ["album", "camera"],
      success: (res) => {
        const file = res.tempFiles[0];
        this.setData({
          danceVideoPath: file.tempFilePath,
          danceVideoName: file.size ? `${Math.round(file.size / 1024)}KB` : "已选择"
        });
      }
    });
  },

  pickMusicAudio() {
    wx.chooseMessageFile({
      count: 1,
      type: "file",
      extension: ["mp3", "m4a", "aac", "wav"],
      success: (res) => {
        const file = res.tempFiles[0];
        this.setData({
          musicAudioPath: file.path,
          referenceVideoPath: "",
          sourceLabel: "音乐音频"
        });
      }
    });
  },

  pickReferenceVideo() {
    wx.chooseMedia({
      count: 1,
      mediaType: ["video"],
      sourceType: ["album"],
      success: (res) => {
        const file = res.tempFiles[0];
        this.setData({
          referenceVideoPath: file.tempFilePath,
          musicAudioPath: "",
          sourceLabel: "参考视频提取音乐"
        });
      }
    });
  },

  resetSource() {
    this.setData({
      musicAudioPath: "",
      referenceVideoPath: "",
      sourceLabel: "未选择"
    });
  },

  onVolumeChange(e) {
    const sliderValue = e.detail.value;
    this.setData({
      sliderValue,
      musicVolume: Number((sliderValue / 100).toFixed(2))
    });
  },

  onBlurToggle(e) {
    this.setData({ blurOthers: e.detail.value });
  },

  submitJob() {
    const { danceVideoPath, musicAudioPath, referenceVideoPath, musicVolume } = this.data;
    if (!danceVideoPath) {
      wx.showToast({ title: "请先选择舞蹈视频", icon: "none" });
      return;
    }
    if (!musicAudioPath && !referenceVideoPath) {
      wx.showToast({ title: "请选择音乐音频或参考视频", icon: "none" });
      return;
    }

    this.setData({
      submitting: true,
      statusMessage: "正在创建任务...",
      jobStatus: "creating",
      downloadUrl: ""
    });

    const sourceMode = musicAudioPath ? "music_audio" : "reference_video";
    wx.request({
      url: `${BASE_URL}/v1/jobs`,
      method: "POST",
      header: { "content-type": "application/json" },
      data: {
        source_mode: sourceMode,
        music_volume: musicVolume,
        blur_others: this.data.blurOthers
      },
      success: (res) => {
        if (res.statusCode !== 200) {
          this.setData({ submitting: false, statusMessage: "任务创建失败" });
          wx.showToast({ title: "任务创建失败", icon: "none" });
          return;
        }
        const body = res.data;
        const jobId = body.job_id;
        this.setData({ jobId, statusMessage: "上传舞蹈视频...", jobStatus: "uploading" });
        this.uploadFile(jobId, "dance_video", danceVideoPath, () => {
          const sourceKind = musicAudioPath ? "music_audio" : "reference_video";
          const sourcePath = musicAudioPath || referenceVideoPath;
          this.setData({ statusMessage: "上传音乐源文件..." });
          this.uploadFile(jobId, sourceKind, sourcePath, () => {
            this.startJob(jobId);
          });
        });
      },
      fail: () => {
        this.setData({ submitting: false, statusMessage: "网络错误" });
        wx.showToast({ title: "网络错误", icon: "none" });
      }
    });
  },

  uploadFile(jobId, kind, filePath, onSuccess) {
    wx.uploadFile({
      url: `${BASE_URL}/v1/jobs/${jobId}/files?kind=${kind}`,
      filePath,
      name: "file",
      success: (res) => {
        if (res.statusCode !== 200) {
          this.setData({ submitting: false, statusMessage: `上传失败: ${kind}` });
          wx.showToast({ title: `上传失败: ${kind}`, icon: "none" });
          return;
        }
        onSuccess();
      },
      fail: () => {
        this.setData({ submitting: false, statusMessage: `网络错误: ${kind}` });
      }
    });
  },

  startJob(jobId) {
    this.setData({ statusMessage: "提交处理任务...", jobStatus: "queued" });
    wx.request({
      url: `${BASE_URL}/v1/jobs/${jobId}/start`,
      method: "POST",
      success: (res) => {
        if (res.statusCode !== 200) {
          this.setData({ submitting: false, statusMessage: "启动任务失败" });
          wx.showToast({ title: "启动任务失败", icon: "none" });
          return;
        }
        this.setData({
          submitting: false,
          jobStatus: "queued",
          statusMessage: "排队处理中"
        });
        this.pollJobStatus();
      },
      fail: () => {
        this.setData({ submitting: false, statusMessage: "网络错误" });
      }
    });
  },

  pollJobStatus() {
    this.stopPolling();
    const timer = setInterval(() => {
      const { jobId } = this.data;
      if (!jobId) {
        this.stopPolling();
        return;
      }
      wx.request({
        url: `${BASE_URL}/v1/jobs/${jobId}`,
        method: "GET",
        success: (res) => {
          if (res.statusCode !== 200) {
            return;
          }
          const body = res.data;
          this.setData({
            jobStatus: body.status,
            statusMessage: body.message || ""
          });
          if (body.status === "succeeded") {
            this.stopPolling();
            this.setData({ downloadUrl: `${BASE_URL}/v1/jobs/${jobId}/download` });
            wx.showToast({ title: "处理完成", icon: "success" });
          }
          if (body.status === "failed") {
            this.stopPolling();
            wx.showToast({ title: "处理失败", icon: "none" });
          }
        }
      });
    }, 2000);
    this.setData({ pollTimer: timer });
  },

  stopPolling() {
    const { pollTimer } = this.data;
    if (pollTimer) {
      clearInterval(pollTimer);
      this.setData({ pollTimer: null });
    }
  },

  saveResult() {
    const { downloadUrl } = this.data;
    if (!downloadUrl) {
      wx.showToast({ title: "暂无可保存视频", icon: "none" });
      return;
    }
    wx.downloadFile({
      url: downloadUrl,
      success: (res) => {
        if (res.statusCode !== 200) {
          wx.showToast({ title: "下载失败", icon: "none" });
          return;
        }
        wx.saveVideoToPhotosAlbum({
          filePath: res.tempFilePath,
          success: () => wx.showToast({ title: "已保存到相册", icon: "success" }),
          fail: () => wx.showToast({ title: "保存失败，请授权", icon: "none" })
        });
      },
      fail: () => wx.showToast({ title: "下载失败", icon: "none" })
    });
  }
});
