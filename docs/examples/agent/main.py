from vllm_handler import VLLMHandler


def main() -> None:
    response = VLLMHandler().generate_chat_response()
    print(response)


if __name__ == "__main__":
    main()
