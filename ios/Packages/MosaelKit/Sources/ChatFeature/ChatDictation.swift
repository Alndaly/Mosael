import AVFoundation
import Foundation
import MosaelCore
import Observation

/// 对话输入框的「按住说话」替身:点一下开始录,再点一下结束并转成文字。
///
/// 录音只落在临时目录,转写请求成功或失败都会删掉;录满 120 秒自动收尾,和后端上限一致。
/// 这一层只管麦克风和文件,「交给哪台服务器转写」由调用方用闭包传进来 —— 它不认直连还是通道。
@MainActor
@Observable
final class ChatDictation {
    enum Phase: Equatable {
        case idle
        case recording
        case transcribing
    }

    private(set) var phase: Phase = .idle
    private(set) var transcript: String?
    private(set) var failure: String?
    /// 录音时长与当前输入电平:录的时候要能看见「它真的在听」,而不是等识别完才知道没声。
    private(set) var elapsed = 0
    private(set) var level: Double = 0

    private var recorder: AVAudioRecorder?
    private var clipURL: URL?
    private var limit: Task<Void, Never>?

    var isRecording: Bool { phase == .recording }

    /// 点一下开始 / 结束。请求期间(转写中)不再接受点击。
    func toggle(using transcribe: @escaping (Data) async throws -> String) async {
        switch phase {
        case .idle:
            await start(using: transcribe)
        case .recording:
            await finish(using: transcribe)
        case .transcribing:
            break
        }
    }

    /// 离开这一页:正在录的丢掉,不留半段文件。
    func cancel() {
        limit?.cancel()
        limit = nil
        recorder?.stop()
        recorder = nil
        discardClip()
        elapsed = 0
        level = 0
        phase = .idle
    }

    func clearTranscript() { transcript = nil }
    func clearFailure() { failure = nil }

    private func start(using transcribe: @escaping (Data) async throws -> String) async {
        guard await microphoneGranted() else {
            failure = String(localized: "没有麦克风权限。到「设置 → Mosael」里打开,再点一次。", bundle: .module)
            return
        }
        let url = FileManager.default.temporaryDirectory
            .appending(path: "mosael-dictation-\(UUID().uuidString).m4a")
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.record, mode: .default)
            try session.setActive(true)

            let settings: [String: Any] = [
                AVFormatIDKey: kAudioFormatMPEG4AAC,
                AVSampleRateKey: 44_100,
                AVNumberOfChannelsKey: 1,
                AVEncoderAudioQualityKey: AVAudioQuality.medium.rawValue,
            ]
            let recorder = try AVAudioRecorder(url: url, settings: settings)
            recorder.isMeteringEnabled = true
            guard recorder.record() else { throw Failure.couldNotRecord }
            self.recorder = recorder
            clipURL = url
            elapsed = 0
            level = 0
            phase = .recording
            armMeter(using: transcribe)
        } catch {
            #if DEBUG
            print("ChatDictation start failed:", error)
            #endif
            try? FileManager.default.removeItem(at: url)
            failure = String(localized: "麦克风没有开起来。确认没有别的 App 正在录音,再试一次。", bundle: .module)
            cancel()
        }
    }

    /// 每 0.1 秒读一次电平和时长;录满 120 秒自己收尾 —— 后端的上限也是 120 秒,
    /// 留在「录音中」只会录出一段注定被拒的音频。
    private func armMeter(using transcribe: @escaping (Data) async throws -> String) {
        limit?.cancel()
        limit = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(100))
                guard !Task.isCancelled, let self, self.phase == .recording, let recorder = self.recorder else { return }
                recorder.updateMeters()
                let power = recorder.averagePower(forChannel: 0)
                self.level = Double(max(0, min(1, (power + 60) / 60)))
                self.elapsed = Int(recorder.currentTime)
                if self.elapsed >= 120 {
                    await self.finish(using: transcribe)
                    return
                }
            }
        }
    }

    private func finish(using transcribe: @escaping (Data) async throws -> String) async {
        limit?.cancel()
        limit = nil
        recorder?.stop()
        recorder = nil
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        guard let url = clipURL else {
            phase = .idle
            return
        }
        clipURL = nil
        elapsed = 0
        level = 0
        phase = .transcribing
        do {
            let data = try Data(contentsOf: url)
            try? FileManager.default.removeItem(at: url)
            guard !data.isEmpty else { throw Failure.emptyRecording }
            let text = try await transcribe(data).trimmingCharacters(in: .whitespacesAndNewlines)
            transcript = text.isEmpty ? nil : text
        } catch {
            try? FileManager.default.removeItem(at: url)
            failure = error.userMessage
        }
        phase = .idle
    }

    private func discardClip() {
        guard let url = clipURL else { return }
        try? FileManager.default.removeItem(at: url)
        clipURL = nil
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func microphoneGranted() async -> Bool {
        await withCheckedContinuation { continuation in
            AVAudioApplication.requestRecordPermission { granted in
                continuation.resume(returning: granted)
            }
        }
    }

    private enum Failure: LocalizedError {
        case couldNotRecord
        case emptyRecording

        var errorDescription: String? {
            switch self {
            case .couldNotRecord: String(localized: "麦克风没有开起来,再试一次。", bundle: .module)
            case .emptyRecording: String(localized: "这一段没有声音,再录一次。", bundle: .module)
            }
        }
    }
}
