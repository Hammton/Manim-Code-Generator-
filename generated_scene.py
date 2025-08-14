from manim import *

class GeneratedScene(Scene):
    def construct(self):
        self.add_sound(r"C:\Users\HARRY\Desktop\manim_code_generator\static\audio\output.mp3")
        # Create the text for the equation
        equation = MathTex(r"y = ax^2 + bx + c")
        # Position the equation at the top of the screen
        equation.to_edge(UP)

        # Create the text for a specific example
        example = MathTex(r"y = 2x^2 + 3x - 2")
        # Position the example equation below the general equation
        example.next_to(equation, DOWN)

        # Create a graph of the example equation
        graph = self.get_graph(
            lambda x: 2*x**2 + 3*x - 2,
            color=BLUE
        )

        # Add the equation, example, and graph to the scene
        self.play(Write(equation))
        self.wait(1)
        self.play(Write(example))
        self.wait(1)
        self.play(Create(graph))
        self.wait(1)

    def get_graph(self, function, color):
        # Define the domain of the graph
        domain=(-10, 10)
        # Create the graph
        graph = FunctionGraph(function, x_range=domain, color=color)
        # Position the graph
        graph.to_edge(DOWN, buff=1)
        return graph
