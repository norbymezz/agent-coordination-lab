import unittest

from coordinator.request_interpreter import RequestInterpreter


class RequestInterpreterTests(unittest.TestCase):

    def setUp(self):
        self.interpreter = RequestInterpreter()

    def test_recognizes_powerpoint_slide_creation(self):
        result = self.interpreter.interpret(
            "Crear una diapositiva de PowerPoint desde un archivo de texto"
        )
        self.assertEqual(result.operation_id, "create_powerpoint_from_text_file")

    def test_recognizes_accented_and_case_variants(self):
        result = self.interpreter.interpret(
            "GENERAR una DIAPOSITIVA de PowerPoint desde un archivo de texto"
        )
        self.assertEqual(result.operation_id, "create_powerpoint_from_text_file")

    def test_extracts_explicit_path_parameters(self):
        result = self.interpreter.interpret(
            'Crear una diapositiva de PowerPoint desde un archivo de texto '
            'input_path="C:\\docs\\source.txt" '
            'output_path="C:\\docs\\result.pptx"'
        )
        self.assertEqual(
            result.parameters["input_path"],
            "C:\\docs\\source.txt",
        )
        self.assertEqual(
            result.parameters["output_path"],
            "C:\\docs\\result.pptx",
        )

    def test_extracts_natural_language_windows_output_path(self):
        result = self.interpreter.interpret(
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto. "
            "El archivo de salida debería ser "
            "D:/Control por voz-prueba/salida/ventas.pptx"
        )

        self.assertEqual(
            result.parameters["output_path"],
            "D:/Control por voz-prueba/salida/ventas.pptx",
        )

    def test_extracts_output_path_from_spoken_save_instruction(self):
        requests_and_expected = (
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo de texto. "
                "Guarda el archivo en D:/control por voz-prueba/salida/ventas.pptx",
                "D:/control por voz-prueba/salida/ventas.pptx",
            ),
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo de texto. "
                "Guarda el archivo en la carpeta D:/control por voz-prueba/salida/ventas.pptx",
                "D:/control por voz-prueba/salida/ventas.pptx",
            ),
            (
                r"Crear una diapositiva de PowerPoint a partir de un archivo de texto. "
                r"bar Guarda el archivo en D:\Control por voz-prueba\Ventas.pptx",
                r"D:\Control por voz-prueba\Ventas.pptx",
            ),
            (
                "Crear una diapositiva de PowerPoint a partir de un archivo de texto. "
                "Quiero que guardes el archivo en "
                "D:/control por voz-prueba/salida/ventas.pptx",
                "D:/control por voz-prueba/salida/ventas.pptx",
            ),
        )

        for request, expected_path in requests_and_expected:
            with self.subTest(request=request):
                result = self.interpreter.interpret(request)
                self.assertEqual(
                    result.parameters["output_path"],
                    expected_path,
                )

    def test_does_not_infer_unsupported_operations(self):
        result = self.interpreter.interpret(
            "Abrir Word y escribir un documento"
        )
        self.assertIsNone(result.operation_id)

    def test_empty_request_is_unrecognized(self):
        result = self.interpreter.interpret("  ")
        self.assertIsNone(result.operation_id)

    def test_rejects_non_string_request(self):
        with self.assertRaises(TypeError):
            self.interpreter.interpret(None)

    def test_explicit_negation_is_not_interpreted_as_creation(self):
        requests = [
            "No quiero crear una diapositiva de PowerPoint a partir de texto",
            "Nunca crear una diapositiva de PowerPoint a partir de texto",
            "Cancelar la creación de una diapositiva de PowerPoint desde un archivo",
        ]

        for request in requests:
            with self.subTest(request=request):
                result = RequestInterpreter().interpret(request)
                self.assertIsNone(result.operation_id)

    def test_terms_must_match_complete_words(self):
        requests = [
            "Quiero recrear una diapositiva de PowerPoint a partir de texto",
            "Quiero crear diapositivapowerpoint desde un archivo",
        ]

        for request in requests:
            with self.subTest(request=request):
                result = RequestInterpreter().interpret(request)
                self.assertIsNone(result.operation_id)

    def test_valid_request_still_recognizes_complete_terms(self):
        request = (
            "Crear una diapositiva de PowerPoint a partir de texto "
            "input_path='source.txt' output_path='result.pptx'"
        )

        result = self.interpreter.interpret(request)

        self.assertEqual(
            result.operation_id,
            "create_powerpoint_from_text_file",
        )
        self.assertEqual(result.parameters["input_path"], "source.txt")
        self.assertEqual(result.parameters["output_path"], "result.pptx")

    def test_correction_does_not_cancel_valid_request(self):
        request = (
            "Crear una diapositiva de PowerPoint a partir de un archivo de texto.\n"
            "Quiero que guardes el archivo en D:\\control por voz-prueba\\ventas.\n"
            "No, no, me equivoqué.\n"
            "Quiero que guardes el archivo en "
            "D:/control por voz-prueba/salida/ventas.pptx"
        )

        result = self.interpreter.interpret(request)

        self.assertEqual(
            result.operation_id,
            "create_powerpoint_from_text_file",
        )
        self.assertEqual(
            result.parameters["output_path"],
            "D:/control por voz-prueba/salida/ventas.pptx",
        )

if __name__ == "__main__":
    unittest.main()
