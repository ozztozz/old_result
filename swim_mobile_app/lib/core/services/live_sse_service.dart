import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import '../config/api_config.dart';

class LiveSseEvent {
  final String event;
  final Map<String, dynamic> data;

  const LiveSseEvent({required this.event, required this.data});
}

/// Backend Redis Pub/Sub -> SSE akışını (text/event-stream) dinleyen hafif istemci.
/// Bağlantı koparsa otomatik yeniden bağlanır; dispose edildiğinde temizlenir.
class LiveSseClient {
  final int? meetId;
  final StreamController<LiveSseEvent> _controller =
      StreamController<LiveSseEvent>.broadcast();

  Dio? _dio;
  CancelToken? _cancelToken;
  Timer? _retryTimer;
  Completer<void>? _retryCompleter;
  bool _disposed = false;
  bool _connecting = false;
  int _retrySeconds = 2;

  LiveSseClient({this.meetId});

  Stream<LiveSseEvent> get stream => _controller.stream;

  String get _endpointPath =>
      meetId != null ? '/live/$meetId/stream/' : '/live/stream/';

  void connect() {
    if (_disposed || _connecting) return;
    _listenLoop();
  }

  Future<void> _listenLoop() async {
    if (_disposed) return;
    _connecting = true;

    while (!_disposed) {
      _cancelToken = CancelToken();
      _dio = Dio(
        BaseOptions(
          baseUrl: ApiConfig.baseUrl,
          connectTimeout: ApiConfig.connectTimeout,
          receiveTimeout: Duration.zero,
          headers: {
            'Accept': 'text/event-stream',
            if (!kIsWeb) 'Cache-Control': 'no-cache',
            ApiConfig.appKeyHeader: ApiConfig.appKeyValue,
          },
        ),
      );

      try {
        final resp = await _dio!.get<ResponseBody>(
          _endpointPath,
          cancelToken: _cancelToken,
          options: Options(responseType: ResponseType.stream),
        );

        _retrySeconds = 2;
        final bodyStream = resp.data?.stream;
        if (bodyStream != null) {
          String currentEvent = 'message';
          final dataBuffer = StringBuffer();

          final lines = bodyStream
              .cast<List<int>>()
              .transform(utf8.decoder)
              .transform(const LineSplitter());

          await for (final line in lines) {
            if (_disposed) break;
            if (line.isEmpty) {
              if (dataBuffer.isNotEmpty) {
                final raw = dataBuffer.toString().trim();
                dataBuffer.clear();
                Map<String, dynamic> parsed = {};
                try {
                  final decoded = jsonDecode(raw);
                  if (decoded is Map<String, dynamic>) {
                    parsed = decoded;
                  }
                } catch (_) {}
                if (!_controller.isClosed) {
                  _controller.add(
                    LiveSseEvent(event: currentEvent, data: parsed),
                  );
                }
              }
              currentEvent = 'message';
              continue;
            }
            if (line.startsWith(':')) {
              continue; // keepalive yorumu
            }
            if (line.startsWith('event:')) {
              currentEvent = line.substring(6).trim();
            } else if (line.startsWith('data:')) {
              if (dataBuffer.isNotEmpty) dataBuffer.write('\n');
              dataBuffer.write(line.substring(5).trim());
            }
          }
        }
      } catch (_) {
        // Ağ kopması veya timeout -> aşağıdaki backoff ile yeniden bağlan
      } finally {
        _dio?.close(force: true);
        _dio = null;
      }

      if (_disposed) break;
      await _waitRetry(Duration(seconds: _retrySeconds));
      _retrySeconds = (_retrySeconds * 2).clamp(2, 15);
    }

    _connecting = false;
  }

  Future<void> _waitRetry(Duration duration) {
    if (_disposed) return Future.value();
    final completer = Completer<void>();
    _retryCompleter = completer;
    _retryTimer?.cancel();
    _retryTimer = Timer(duration, () {
      _retryTimer = null;
      if (!completer.isCompleted) completer.complete();
    });
    return completer.future;
  }

  void dispose() {
    _disposed = true;
    _retryTimer?.cancel();
    _retryTimer = null;
    if (_retryCompleter != null && !_retryCompleter!.isCompleted) {
      _retryCompleter!.complete();
    }
    _retryCompleter = null;
    _cancelToken?.cancel('disposed');
    _dio?.close(force: true);
    _controller.close();
  }
}
