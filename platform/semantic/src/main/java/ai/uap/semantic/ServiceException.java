package ai.uap.semantic;

final class ServiceException extends RuntimeException {
    final int status;
    final String code;
    ServiceException(int status, String code, String message) { super(message); this.status = status; this.code = code; }
}
